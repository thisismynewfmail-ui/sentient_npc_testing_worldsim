"""The NPC Display Stand, on the server: a shallow alien plate that holds a person in a floating stasis field.

In creative mode, J aimed at the plate with a capsule selected puts that capsule's person into the stand's field: they
float above the plate, held at wrists and ankles by energy cuffs, turned by the field.  The field holds the body in
stasis (no meter moves, wounds neither bleed nor heal, no ageing, a pregnancy paused) while the mind goes on (the
person's feelings, lines and modes are ai/display_mind.py's; the lines ai/display_lines.py's; the lasting harm
ai/trauma.py's).  Right-clicking the plate opens its settings (rotation, height, limb spread, colour...), which apply
live in every browser (web/js/display.js, displaymenu.js).

Three places say who is held where, kept in step here:
  * the person's record n.d["display"] (authoritative; mirrored in the index as sm["display"], with sm["pinned"]),
  * the stand's tile (a "display" tile entity: owner, settings, occupant - always replaced, never edited in place,
    because the HTTP thread serialises tiles for chunk payloads while the game thread runs),
  * the registry displays.json (stands by cell: occupant, owner, colour) - the only record that a cell *was* a stand
    once its block is gone, and of stands in chunks that are not loaded.

DisplayStands is a session subsystem: step(dt), save(), restore(), on_join(conn), on_message(conn, msg),
on_block_placed(...), on_block_broken(...).  Every public entry point catches its own errors (errors.report), so the
stand never stops the game loop - and the held person's body is pinned first and again in a finally, so a failing
mind never lets them move.  Nothing here is sexual: the field is a restraint and stasis device for unwilling people;
its pose envelope (display_cfg.leg_eff/envelope), the light's sheath over anyone underdressed and the refusals below
(no clothes changed, no touching, nothing given into cuffed hands) are safety rules.
"""
import json
import math
import os
import random

from ..core.rng import clamp
from ..core import errors
from ..world import blocks as B
from ..world.chunk import H as CHUNK_H
from ..items import items as I
from ..items import clothing as C
from ..ai import nav
from ..ai import perception as P
from ..ai import situation as SIT
from ..ai import society as SOCIETY
from ..ai import actions as A
from ..ai import display_mind as DM
from ..ai import display_lines as DL
from ..ai import trauma as TR
from ..life.npc import NPC
from ..life.genome import Genome, human_phenotype
from ..life.memory import GAME_HOUR, GAME_DAY
from ..persist import writer
from .world import untracked
from . import display_cfg as DC
from .display_cfg import (DEFAULTS, BUILTIN_PRESETS, BUILTIN_ORDER, PLATE_H, FIELD_PAD, HEAD_MARGIN, CHILD_AGE, COOL_S,
                          MENU_REACH, PLACE_REACH, PRESET_MAX, CFG_KEYS_MAX, RATES, ENTER_POSE, LEG_RAD, KO_S, SHEATH_EXPO,
                          BODY, NO_LIMIT, clean_cfg, strain, person_factor)

MSGS = ("display_cfg", "display_release", "display_preset", "display_reset", "display_close")
BUCKET_RATE, BUCKET_BURST = 12.0, 6.0     # settings messages per stand: a token bucket (per real second, burst)
GATHER_S = 1.2                            # a settings change is felt once it has rested this long (or on "final")
PUSH_R = 0.75                             # walkers within this of an occupied field's axis are moved out of it
ONLOOK_R = 12.0                           # a stand is noticed from this far (with a clear line to its plate)
NEAR_DEVICE_R = 10.0


def toward(a, b, step):
    """a moved toward b by at most step."""
    if a < b:
        return min(b, a + step)
    return max(b, a - step)


def wrap(a):
    """An angle in [-pi, pi)."""
    return (a + math.pi) % math.tau - math.pi


def _r3(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(v, 3) if math.isfinite(v) else 0.0


def height_m(phen):
    """A phenotype's standing height in metres (life/genome.py human_phenotype keeps metres; a value in centimetres,
    as an older record might hold, is read as such)."""
    h = (phen or {}).get("height", 175.0)
    try:
        h = float(h)
    except (TypeError, ValueError):
        h = 175.0
    if not math.isfinite(h):
        h = 175.0
    if h > 3.0:
        h /= 100.0
    return clamp(h, 0.5, 2.5)


def body_height(n):
    """The person's standing height in metres."""
    return height_m(getattr(n, "phen", None))


def held_words(secs):
    """How long someone has been held, as they would say it."""
    h = secs / GAME_HOUR
    if h < 2:
        return "a little while"
    if h < 12:
        return "for hours"
    if h < 48:
        return "for a day"
    return "for days"


def _hands_up(H, arm):
    """How high the raised hands are above the feet (at shoulder height or below: the shoulders)."""
    A_ = 0.20 + arm * 2.40
    return BODY["sh_y"] * H + max(0.0, -math.cos(A_)) * BODY["arm"] * H


def cell_of(d):
    """The stand's cell (three ints) from a held person's record, or None (a damaged or hand-edited record)."""
    try:
        at = d.get("at")
        return int(at[0]), int(at[1]), int(at[2])
    except (TypeError, ValueError, IndexError, KeyError, AttributeError, OverflowError):
        return None


def _fnum(v, lo, hi, dflt):
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return dflt
    return min(hi, max(lo, v)) if math.isfinite(v) else dflt


def sane_record(d, now):
    """Make a held person's record safe to use as it comes from a save (hand-edited, damaged, older): the cell three
    ints, times and the field's current values finite numbers in their ranges, the room limits a dict, the lists and
    maps what they should be.  False when it can't be used at all (no cell): the person is let go."""
    c = cell_of(d)
    if c is None:
        return False
    d["at"] = list(c)
    d["t"] = _fnum(d.get("t"), -1e12, 1e12, now)
    d["last"] = _fnum(d.get("last"), -1e12, 1e12, now)
    d["h"] = _fnum(d.get("h"), 0.05, 2.5, DEFAULTS["height"])
    d["arm"] = _fnum(d.get("arm"), 0.0, 1.0, ENTER_POSE["arm"])
    d["leg"] = _fnum(d.get("leg"), 0.0, 1.0, ENTER_POSE["leg"])
    d["hip"] = _fnum(d.get("hip"), DC.HIP_RANGE[0], DC.HIP_RANGE[1], ENTER_POSE["hip"])
    d["tilt"] = _fnum(d.get("tilt"), -DC.TILT_MAX, DC.TILT_MAX, 0.0)
    d["preg0"] = _fnum(d.get("preg0"), 0.0, 1.0, 0.0)
    for k in ("fat", "peak", "fpk"):
        d[k] = _fnum(d.get(k), 0.0, 1.0, 0.0)
    for k in ("spin", "shown"):
        d[k] = _fnum(d.get(k), 0.0, 1e9, 0.0)
    lim = d.get("lim")
    if not isinstance(lim, dict):
        d["lim"] = dict(NO_LIMIT)
    else:
        d["lim"] = {"h": _fnum(lim.get("h"), 0.05, 2.5, 2.5), "arm": _fnum(lim.get("arm"), 0.0, 1.0, 1.0),
                    "leg": _fnum(lim.get("leg"), 0.0, 1.0, 1.0), "ok": bool(lim.get("ok", True))}
    d["sheath"] = bool(d.get("sheath"))
    if not isinstance(d.get("flags"), list):
        d["flags"] = []
    if not isinstance(d.get("seen"), dict):
        d["seen"] = {}
    if not isinstance(d.get("v"), int) or isinstance(d.get("v"), bool):
        d["v"] = 0
    return True


class DisplayStands:
    def __init__(self, session):
        self.s = session
        self.path = os.path.join(session.dir, "displays.json")
        self.stands = {}            # (x, y, z) -> {"occ", "by", "t", "col"}  (the registry, saved as displays.json)
        self.held_ids = session.npcs.displayed     # the SAME set object as NPCManager.displayed: only mutated in place
        self.pending = {}           # (x, y, z) -> {"patch": {...}, "final": bool, "by": id}  rate-limited settings
        self.bucket = {}            # (x, y, z) -> [tokens, last tick time]
        self.gather = {}            # nid -> {"old": cfg, "t": tick time of the last change, "final": bool, "by": id}
        self.menu_at = None         # the stand whose panel the player has open (the captor at the controls)
        self._lost = {}             # (x, y, z) -> (tick, cause): a stand removed other than by break_block (an item is owed)
        self._cols = {}             # (x, z) -> (y0, y1): occupied fields' columns (path cost, walkers kept out)
        self._t1 = self._t2 = self._t5 = self._tp = -1e9
        session.world.listeners.append(self._on_block)
        session.chunk_hooks.append(self._on_chunk)

    # ================================================================== small helpers
    def _now(self):
        return self.s.clock.t

    def _tt(self):
        """Real (tick) seconds: what the field's turning and ramps run on (a time-scale change doesn't speed them)."""
        return self.s.tick_n * 0.05

    def _notify(self, conn, text, kind="info"):
        if conn is not None:
            self.s.send(conn, {"t": "notify", "kind": kind, "text": text})
        else:
            self.s.notify(kind, text)

    @staticmethod
    def _cell(msg):
        try:
            return int(msg["x"]), int(msg["y"]), int(msg["z"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None

    def is_stand(self, cell):
        return self.s.world.get(cell[0], cell[1], cell[2]) == B.DISPLAY_STAND

    def _color(self, cell):
        try:
            cell = (int(cell[0]), int(cell[1]), int(cell[2]))
        except (TypeError, ValueError, IndexError, OverflowError):
            return DEFAULTS["color"]
        st = self.stands.get(cell)
        if st and st.get("col"):
            return st["col"]
        t = self.s.world.get_tile(*cell)
        if t and t.get("type") == "display":
            return clean_cfg(t.get("cfg"))[0]["color"]
        return DEFAULTS["color"]

    def _pf(self, n):
        return person_factor(n.age, n.stats.get("endurance", 0.5), n.stats.get("strength", 0.5))

    def _cfg_of(self, nid):
        """The settings of the field that holds this (active) person - the last ones seen."""
        n = self.s.npcs.active.get(nid)
        rt = getattr(n, "disp_rt", None) if n is not None else None
        return (rt or {}).get("cfg") or DEFAULTS

    # ================================================================== tiles and the registry
    def new_tile(self, actor, x, y, z):
        """The tile of a stand just placed: default settings, facing whoever put it there (the player)."""
        cfg = dict(DEFAULTS)
        by = actor[1] if actor and len(actor) > 1 else None
        if actor and actor[0] == "player":
            p = self.s.player
            dx, dz = p.pos[0] - (x + 0.5), p.pos[2] - (z + 0.5)
            if dx * dx + dz * dz > 1e-6:
                yaw = math.atan2(-dx, -dz)
                cfg = clean_cfg({"face": (-math.degrees(yaw)) % 360.0}, base=cfg)[0]
        return {"type": "display", "v": 1, "by": by, "t": round(self._now(), 1), "occ": None, "name": None, "since": None,
                "cool": 0.0, "cfg": cfg}

    def tile(self, cell, create=True):
        """The stand's tile at cell (None unless the cell is a stand in a loaded chunk): made quietly if missing (a
        stand set down by an admin command or a world edit)."""
        x, y, z = cell
        w = self.s.world
        if w.get(x, y, z) != B.DISPLAY_STAND:
            return None
        t = w.get_tile(x, y, z)
        if t is not None and t.get("type") == "display":
            return t
        if not create:
            return None
        t = self.new_tile(None, x, y, z)
        w.update_tile(x, y, z, t, notify=False)
        self._register((x, y, z), t)
        return t

    def _set_tile(self, cell, nt, broadcast=True):
        """Store a new tile dict (copy-on-write: the old one is never changed), quietly - no re-mesh in the browsers -
        and tell every browser with display_state."""
        x, y, z = cell
        self.s.world.update_tile(x, y, z, nt, notify=False)
        st = self.stands.get((x, y, z))
        if st is not None:
            st["occ"] = nt.get("occ")
            st["col"] = (nt.get("cfg") or {}).get("color") or st.get("col") or DEFAULTS["color"]
        if broadcast:
            self._broadcast_state((x, y, z), nt)

    def _bump(self, tile, **kw):
        """A copy of the tile with these changes and its version moved on (+1 on every change of a tile: browsers keep
        whichever of a chunk payload's tile and a display_state is newer)."""
        nt = dict(tile)
        nt.update(kw)
        nt["v"] = int(tile.get("v") or 0) + 1
        return nt

    def _register(self, cell, tile=None):
        cell = tuple(cell)
        st = self.stands.get(cell)
        if st is None:
            st = self.stands[cell] = {"occ": None, "by": None, "t": None, "col": DEFAULTS["color"]}
        if tile is not None:
            st["occ"] = tile.get("occ")
            st["by"] = tile.get("by")
            st["t"] = tile.get("t")
            st["col"] = clean_cfg(tile.get("cfg"))[0]["color"]
        return st

    def _state_msg(self, cell, t):
        cfg = clean_cfg(t.get("cfg"))[0]
        occ = t.get("occ")
        n = self.s.npcs.active.get(occ) if occ else None
        held = n is not None and n.d.get("display")
        lim = (n.d.get("display") or {}).get("lim") if held else None
        if lim is None:
            lim = self._room(cell, 1.75, cfg)
        # pf: the occupant's body factor, so an open panel's comfort meter stays right when someone else is put in
        return {"t": "display_state", "pos": list(cell), "cfg": cfg, "v": int(t.get("v") or 0), "occ": occ, "name": t.get("name"),
                "since": t.get("since"), "cool": t.get("cool") or 0.0, "lim": lim, "pf": round(self._pf(n), 3) if held else 1.0, "gone": False}

    def _broadcast_state(self, cell, tile=None):
        t = tile if tile is not None else self.tile(cell, create=False)
        if t is None:
            return
        self.s.app.broadcast(self._state_msg(tuple(cell), t))

    def _claim(self, at, n, tile):
        """A tile naming nobody while the person's record names it: the record wins (a lost tile write)."""
        d = n.d["display"]
        nt = self._bump(tile, occ=n.id, name=n.d.get("first"), since=d.get("t"))
        self._set_tile(tuple(at), nt)
        return nt

    def _holders(self):
        """Who the records say is held where: {(x, y, z): nid} of the living - the people in the world by their own
        record, the rest by the index's mirror of it (as check() reads them)."""
        out = {}
        mgr = self.s.npcs
        for nid, n in mgr.active.items():
            if n.alive and n.d.get("display"):
                c = cell_of(n.d["display"])
                if c is not None:
                    out[c] = nid
        for nid, sm in mgr.index.items():
            at = sm.get("display")
            if not at or not sm.get("alive") or nid in mgr.active:
                continue
            c = cell_of({"at": at})
            if c is not None:
                out.setdefault(c, nid)
        return out

    # ================================================================== persistence
    def save(self):
        stands = {"%d,%d,%d" % c: {"occ": st.get("occ"), "by": st.get("by"), "t": st.get("t"), "col": st.get("col")}
                  for c, st in self.stands.items()}
        writer.write_json(self.path, {"v": 1, "stands": stands})

    def restore(self):
        writer.flush()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        self.stands = {}
        for k, v in ((d or {}).get("stands") or {}).items() if isinstance(d, dict) else ():
            try:
                c = tuple(int(p) for p in str(k).split(","))
            except ValueError:
                continue
            if len(c) != 3 or not isinstance(v, dict):
                continue
            col = v.get("col")
            self.stands[c] = {"occ": v.get("occ") if isinstance(v.get("occ"), str) else None, "by": v.get("by"), "t": v.get("t"),
                              "col": clean_cfg({"color": col})[0]["color"]}
        try:
            self.check()
        except Exception:
            errors.report("checking the display stands")

    def check(self):
        """Bring records, tiles and the registry into step (each join, and after a load).  The records say who is held
        where (the people in the world by their own record, the rest by the index's mirror of it): a loaded cell that is
        no stand lets its person go; two records naming one stand (a damaged save) keep the registry's occupant; the
        registry and every loaded tile then follow the records."""
        mgr = self.s.npcs
        w = self.s.world
        cands = []                                          # (nid, cell or None)
        for nid, n in list(mgr.active.items()):
            if n.alive and n.d.get("display"):
                cands.append((nid, cell_of(n.d["display"])))
        held_here = {nid for nid, _ in cands}
        for nid, sm in list(mgr.index.items()):
            if not sm.get("display") or nid in held_here:
                continue
            if not sm.get("alive") or nid in mgr.active:
                sm.pop("display", None)                     # (dead, or in the world and not held any more)
                continue
            cell = cell_of({"at": sm["display"]})
            if cell is None:                                # a damaged mirror: the record itself says where
                cell = cell_of((mgr.load_record(nid) or {}).get("display") or {})
                if cell is not None:
                    sm["display"] = list(cell)
            cands.append((nid, cell))
        claimed = {}
        for nid, cell in cands:
            if cell is None:
                self._let_go(nid, "gone")                  # (a damaged record: let go where they are)
                sm = mgr.index.get(nid)
                if sm is not None:
                    sm.pop("display", None)
                continue
            bid = w.get(*cell)
            if bid is not None and bid != B.DISPLAY_STAND:
                self._let_go(nid, "gone")                  # the stand is gone: they drop free
                continue
            other = claimed.get(cell)
            if other is not None:
                keep = (self.stands.get(cell) or {}).get("occ")
                loser = other if keep == nid else nid      # one person per stand: the registry's occupant stays
                claimed[cell] = nid if loser == other else other
                self._let_go(loser, "gone")
                continue
            claimed[cell] = nid
        for cell in claimed:
            if cell not in self.stands:
                self._register(cell)
        for cell, st in self.stands.items():
            st["occ"] = claimed.get(cell)
        for cell, st in list(self.stands.items()):
            t = self.tile(cell, create=False)
            who = st.get("occ")
            if t is not None and t.get("occ") != who:
                sm = mgr.index.get(who) if who else None
                self._set_tile(cell, self._bump(t, occ=who, name=(sm or {}).get("first") if who else None,
                                                since=(t.get("since") or round(self._now(), 1)) if who else None))

    def _let_go(self, nid, why):
        """Let someone go wherever they are (in the world or in the background)."""
        n = self.s.npcs.active.get(nid)
        if n is not None:
            if n.d.get("display"):
                self.release(n, why)
            else:
                sm = self.s.npcs.index.get(nid)
                if sm is not None:
                    sm.pop("display", None)
        else:
            self.release_record(nid, why)

    # ================================================================== the world: placing, chunks, removal
    def on_block_placed(self, x, y, z, bid, meta, actor):
        if bid != B.DISPLAY_STAND:
            return
        try:
            t = self.tile((x, y, z))          # (made quietly if it has none: a stand put there some other way)
            self._register((x, y, z), t)
        except Exception:
            errors.report("placing a display stand")

    def on_block_broken(self, x, y, z, bid, meta, tile, cause):
        if bid == B.DISPLAY_STAND:
            self._lost.pop((x, y, z), None)  # break_block dropped the item (or, with drop=False, meant not to)

    def _on_block(self, x, y, z, bid, meta, cause):
        """A world listener (inside every world.set): a stand set down is registered; a registered stand's cell
        changed to anything else lets its occupant go and owes its item unless break_block drops it."""
        try:
            if bid == B.DISPLAY_STAND:
                if (x, y, z) not in self.stands:
                    t = self.s.world.get_tile(x, y, z)
                    self._register((x, y, z), t if t is not None and t.get("type") == "display" else None)
                return
            st = self.stands.get((x, y, z))
            if st is None:
                return
            self.stands.pop((x, y, z), None)
            col = st.get("col") or DEFAULTS["color"]        # the tile may be gone already (air drops it)
            w = self.s.world
            t = w.get_tile(x, y, z)
            if t is not None and t.get("type") == "display":
                w.set_tile(x, y, z, None)                   # a block set over it would keep the old tile otherwise
            occ = st.get("occ")
            why = "broken" if (isinstance(cause, (tuple, list)) and cause and cause[0] == "player") else "gone"
            if occ:
                n = self.s.npcs.active.get(occ)
                if n is not None:
                    d = n.d.get("display")
                    if d and cell_of(d) == (x, y, z):
                        self.release(n, why, col=col)
                else:
                    self.release_record(occ, why, cell=(x, y, z))
                self.s.app.broadcast({"t": "fx", "kind": "display_break", "at": [x, y, z], "color": col})
            self._lost[(x, y, z)] = (self.s.tick_n, cause)
            self.pending.pop((x, y, z), None)
            self.bucket.pop((x, y, z), None)
            if self.menu_at == (x, y, z):
                self.menu_at = None
            self.s.app.broadcast({"t": "display_state", "pos": [x, y, z], "gone": True})
        except Exception:
            errors.report("a display stand's block changing")

    def _on_chunk(self, ch):
        """A chunk arrived (game thread): register its stands, drop display tiles left on other blocks, and make each
        tile agree with the records (a tile naming nobody is claimed, one naming someone not held there is cleared).
        Tiles are replaced, never edited (the HTTP thread may be serialising this chunk)."""
        try:
            tiles = [(i, t) for i, t in list(ch.tiles.items()) if isinstance(t, dict) and t.get("type") == "display"]
            if not tiles:
                return
            holders = None
            mgr = self.s.npcs
            changed = False
            fixed = []
            for i, t in tiles:
                col, y = divmod(i, CHUNK_H)
                x = ch.cx * 16 + (col >> 4)
                z = ch.cz * 16 + (col & 15)
                cell = (x, y, z)
                if ch.ids[i] != B.DISPLAY_STAND:
                    ch.tiles.pop(i, None)                   # a stale tile (an old crash): gone
                    changed = True
                    continue
                if holders is None:
                    holders = self._holders()
                who = holders.get(cell)
                occ = t.get("occ")
                nt = None
                if who != occ:
                    if who is None:
                        nt = self._bump(t, occ=None, name=None, since=None)
                    else:
                        sm = mgr.index.get(who) or {}
                        nt = self._bump(t, occ=who, name=sm.get("first"), since=t.get("since") or round(self._now(), 1))
                if nt is not None:
                    ch.tiles[i] = nt
                    t = nt
                    changed = True
                    fixed.append((cell, nt))
                self._register(cell, t)
            if changed:
                ch.dirty = True
                ch.touched = True
                ch.version += 1
            for cell, nt in fixed:
                self._broadcast_state(cell, nt)             # (a browser that got the payload first keeps the newer v)
        except Exception:
            errors.report("a chunk's display stands")

    # ================================================================== the room round a stand
    def _room(self, at, H, cfg):
        """What the space round the stand allows a body of height H (m) held at these settings: {"h": the highest the
        feet may float above the plate, "arm"/"leg": the widest spread, "ok": whether the body fits at all}.  No part
        of the body - raised hands included - and no part of the column passes into a block: a low ceiling lowers the
        person (and brings raised arms down), close walls draw the arms and legs in."""
        w = self.s.world
        x, y, z = int(at[0]), int(at[1]), int(at[2])
        plate = y + PLATE_H
        ceil = None
        for yy in range(y + 1, y + 7):
            bid = w.get(x, yy, z)
            if bid is None:
                break                                    # not loaded: no ceiling known
            if not bid:
                continue
            bx = nav.block_boxes(w, x, yy, z, bid)
            if bx:
                ceil = yy + min(b[1] for b in bx)
                break
        free = (ceil - plate if ceil is not None else 9.0) - HEAD_MARGIN
        arm_t = clamp(float(cfg.get("arm", DEFAULTS["arm"])))
        top = max(H, _hands_up(H, arm_t))
        ok = free - H >= 0.05
        h = clamp(free - top, 0.0, 2.5)
        arm_max = 1.0                                    # (the limits are the room's, whatever the settings ask for)
        if h < 0.05:
            h = 0.05                                     # the raised hands would touch: the field lowers the arms
            a = 1.0
            while a > 0.0 and _hands_up(H, a) > free - 0.05:
                a = max(0.0, a - 0.02)
            arm_max = a
            top = max(H, _hands_up(H, min(arm_t, a)))
        # the walls round the column, where the body really is (feet at the height the field will hold them at)
        hh = max(0.05, min(float(cfg.get("height", DEFAULTS["height"])), h))
        lo, hi = plate + hh, plate + hh + top
        blocked = False
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if (dx or dz) and not blocked:
                    for yy in range(int(math.floor(lo)), int(math.floor(hi)) + 1):
                        bid = w.get(x + dx, yy, z + dz)
                        if not bid:
                            continue
                        if any(yy + b[1] < hi and yy + b[4] > lo for b in nav.block_boxes(w, x + dx, yy, z + dz, bid)):
                            blocked = True
                            break
        wmax = (0.45 if blocked else 1.45) - 0.05        # metres from the axis the limbs may reach
        a = 1.0
        while a > 0.0 and BODY["sh_w"] * H + BODY["arm"] * H * math.sin(0.20 + a * 2.40) > wmax:
            a = max(0.0, a - 0.02)
        arm = min(arm_max, a)
        leg = 1.0
        while leg > 0.0 and BODY["hip_w"] * H + BODY["leg"] * H * math.sin(leg * LEG_RAD) > wmax:
            leg = max(0.0, leg - 0.05)
        # (rounded down: a limit is never a hair above what the room allows)
        return {"h": math.floor(h * 1000.0) / 1000.0, "arm": math.floor(arm * 1000.0 + 1e-6) / 1000.0,
                "leg": math.floor(leg * 1000.0 + 1e-6) / 1000.0, "ok": bool(ok)}

    def _top(self, n, d):
        """The held body's top above its feet: the head, or the raised hands."""
        H = body_height(n)
        return max(H, _hands_up(H, d.get("arm", 0.0)))

    # ================================================================== putting someone in
    def place_from_capsule(self, conn, cell, nid=None):
        """J at the stand with a capsule chosen (Session._m_capsule op "display", creative only): that person into the
        field - or a notice saying why not, the person staying in the canister.  The caller sends the canister after."""
        try:
            return self._place_from_capsule(conn, cell, nid)
        except Exception:
            errors.report("putting someone into a display stand")
            return None

    def _place_from_capsule(self, conn, cell, nid):
        p = self.s.player
        mgr = self.s.npcs
        w = self.s.world
        x, y, z = (int(v) for v in cell)
        if w.get(x, y, z) != B.DISPLAY_STAND and w.get(x, y - 1, z) == B.DISPLAY_STAND:
            y -= 1                                        # the cell above the plate (a face offset): the stand under it
        if w.get(x, y, z) != B.DISPLAY_STAND:
            return None
        cell = (x, y, z)
        if not p.capsules:
            return self._notify(conn, "Your canister is empty: catch someone with J first.")
        if math.dist((x + 0.5, y, z + 0.5), p.pos) > PLACE_REACH:
            return self._notify(conn, "Too far away to reach the stand.")
        tile = self.tile(cell)
        now = self._now()
        if tile.get("occ"):
            occ = tile["occ"]
            name = tile.get("name") or mgr.name_of(occ)
            return self._notify(conn, "The field already holds %s. (J on them takes them out.)" % name)
        if (tile.get("cool") or 0.0) > now:
            return self._notify(conn, "The field is still recovering (%d s)." % max(1, int(math.ceil(tile["cool"] - now))))
        entry = next((c for c in p.capsules if c.get("id") == nid), None) if nid else None
        entry = entry or p.capsules[-1]
        sm = mgr.index.get(entry.get("id"))
        if sm is None or not sm.get("alive"):
            if entry in p.capsules:
                p.capsules.remove(entry)                  # that entry, not the last one
            return self._notify(conn, "Nobody in that capsule any more.")
        if (sm.get("age") or 0.0) < CHILD_AGE:
            return self._notify(conn, "The field won't take a child.")
        rec = mgr.load_record(entry["id"]) or {}
        try:
            ph = human_phenotype(Genome.from_json(rec.get("genome")), float(rec.get("age", sm.get("age", 30.0)) or 30.0),
                                 rec.get("diet", 0.6), rec.get("wealth01", 0.5), rec.get("activity_level", 0.5))
            Hm = height_m(ph)
        except Exception:
            Hm = 1.75
        cfg = clean_cfg(tile.get("cfg"))[0]
        if not self._room(cell, Hm, cfg)["ok"]:
            return self._notify(conn, "There's no room above the stand for the field.")
        cx, cz = x + 0.5, z + 0.5

        def inside(pos):
            return abs(pos[0] - cx) < 0.8 and abs(pos[2] - cz) < 0.8 and y - 0.5 < pos[1] < y + 3.5
        for o in mgr.active.values():
            if inside(o.pos):
                if not o.alive:
                    return self._notify(conn, "There's a body on the stand.")
                return self._notify(conn, "Someone is standing on the stand.")
        if inside(p.pos):
            return self._notify(conn, "Step off the stand first.")
        n = self.enter(cell, entry, by=p.id)
        if n is None:
            return self._notify(conn, "Couldn't bring them out here - try again.")
        if n.d.get("display"):
            self._notify(conn, "%s is held in the field. Right-click the stand for its settings." % n.d.get("first", n.name), "system")
        return n

    def enter(self, cell, entry, by):
        """Bring the canister's person out of the capsule into the field.  All-or-nothing about where they end up: the
        moment activate() has brought them into the world they leave the canister; if anything after that fails before
        the hold is in place they are set down beside the stand (as a capsule release) - never in the world and the
        canister both, never floating unheld.  Returns the NPC, or None (still in the canister)."""
        mgr = self.s.npcs
        p = self.s.player
        nid = entry["id"]
        sm = mgr.index[nid]
        x, y, z = cell
        tile = self.tile(cell)
        cfg = clean_cfg(tile.get("cfg"))[0]
        sm["state"] = "background"
        n = mgr.activate(nid, at=[x + 0.5, y + PLATE_H + 0.01, z + 0.5])    # (snaps to a standable cell: pinned below)
        if n is None:
            sm["state"] = "capsule"
            return None
        if entry in p.capsules:
            p.capsules.remove(entry)                      # in the world now: out of the canister at once
        try:
            return self._take(n, cell, tile, cfg, by)
        except Exception:
            errors.report("the display field taking someone", who=nid)
            if not n.d.get("display"):
                self._set_down_plain(n, cell)
            return n

    def _take(self, n, cell, tile, cfg, by):
        mgr = self.s.npcs
        p = self.s.player
        nid = n.id
        sm = mgr.index[nid]
        x, y, z = cell
        now = mgr.now()
        caught = n.d.pop("capsule", None) or {}
        # the real body and needs, as they were when caught (activate applied the index's)
        rb = n.d.get("body") or {}
        for k in ("hunger", "thirst", "energy"):
            if k in rb:
                setattr(n.body, k, rb[k])
        for k, v in ((n.d.get("mind") or {}).get("needs") or {}).items():
            if k in n.mind.needs:
                n.mind.needs[k] = v
        # awake and steady: the field holds them up (as the capsule sets them down awake)
        n.body.unconscious = False
        n.body.collapsed = False
        n.body.consciousness = max(n.body.consciousness, 0.7)
        n.sleeping = False
        n.sitting = None
        stripped = self._strip_collar(n)
        lim = self._room(cell, body_height(n), cfg)
        bp = n.body.pregnant
        if bp and bp.get("t0") is not None and bp.get("due"):
            bp["paused"] = round(now, 1)                  # the pregnancy stops here
        d = {"at": [x, y, z], "by": by, "t": round(now, 1), "how": "capsule", "from": caught.get("from"), "town": caught.get("town"),
             "preg0": round(self._preg_at(n, now), 4), "h": round(max(0.05, min(cfg["height"], lim["h"])), 3),
             "arm": min(ENTER_POSE["arm"], lim["arm"]), "leg": min(ENTER_POSE["leg"], lim["leg"]), "hip": ENTER_POSE["hip"],
             "tilt": 0.0, "lim": lim, "sheath": C.modesty_state(n.outfit) > SHEATH_EXPO,
             "fat": 0.0, "spin": 0.0, "peak": 0.0, "fpk": 0.0, "shown": 0.0, "v": int(tile.get("v") or 0), "last": round(now, 1),
             "flags": [], "seen": {}}
        n.d["display"] = d                                # from here on they are held: update_held pins them
        n.yaw = -math.radians(cfg["face"])
        self._pin(n, d)
        n.look = ("ent", p.id) if by == p.id else None
        n.d["loc"] = {"kind": "street", "key": None}
        n.disp_rt = None
        rt = self._rt(n, now)                             # fresh for this hold (DM.on_enter may add to it)
        rt["stripped"] = bool(stripped)                   # (the mind knows the collar fell away)
        # the stand, the index, the registry
        nt = self._bump(tile, occ=nid, name=n.d.get("first"), since=round(now, 1))
        rt["cfg"], rt["cfg_v"] = cfg, nt["v"]
        d["v"] = nt["v"]
        self._set_tile(cell, nt)
        st = self._register(cell, nt)
        st["by"], st["t"] = tile.get("by"), tile.get("t")
        sm["display"] = [x, y, z]
        sm["pinned"] = True
        sm["pos"] = [round(v, 3) for v in n.pos]
        sm["pos_valid"] = True
        sm.pop("exp", None)
        n.d.pop("exp", None)                              # off any expedition (it drops them as "taken")
        self.held_ids.add(nid)
        self._col_of(n, d)
        n.d["app_v"] = n.d.get("app_v", 0) + 1
        # what it does to them, the crime in plain sight, the field action - each on its own, so a failing piece of the
        # mind never undoes the hold
        for what, fn in (("the field's first moments", lambda: DM.on_enter(mgr, n, by, cfg, caught)),
                         ("witnesses", lambda: mgr.witness(n.pos, "kidnapping", by, nid)),
                         ("the field action", lambda: self._start_action(n, [x, y, z], first=True))):
            try:
                fn()
            except Exception:
                errors.report("the display field: " + what, who=nid)
        self.s.app.broadcast({"t": "fx", "kind": "display_in", "id": nid, "at": [x, y, z], "pos": [round(v, 2) for v in n.pos],
                              "color": cfg["color"]})
        return n

    def _start_action(self, n, at, first=False):
        br = self.s.npcs.brains.get(n.id)
        if br is not None and n.d.get("display"):
            br.switch(A.Displayed(stand=list(at), first=bool(first)), self.s.npcs)

    def _preg_at(self, n, now):
        """How far along a pregnancy is - as of the moment it was paused, if it is."""
        bp = n.body.pregnant
        if not bp or bp.get("t0") is None or not bp.get("due") or bp["due"] <= bp["t0"]:
            return 0.0
        t = bp.get("paused", now)
        return clamp((t - bp["t0"]) / (bp["due"] - bp["t0"]))

    def _strip_collar(self, n):
        """Someone caught wearing the NPC Collar: it unlocks as the field takes them and comes back to the player (a
        hook's collar into the pack; the chain in hand let go)."""
        col = n.d.pop("collar", None)
        if not col:
            return False
        p = self.s.player
        hk = col.get("hook")
        if hk:
            item = hk.get("item") or I.make("npc_collar")
            item.pop("on", None)
            left = p.inv.add(item)
            if left:
                self.s.entities.drop(left, (p.pos[0], p.pos[1] + 1.0, p.pos[2]))
            self.s.app.broadcast({"t": "fx", "kind": "collar_unhook", "id": n.id, "pos": hk.get("at")})
        if p.leash == n.id:
            p.leash = None
            self.s.app.broadcast({"t": "leash", "id": None})
        for it in p.inv.slots:
            if it and it.get("k") == "npc_collar" and it.get("on") == n.id:
                it.pop("on", None)
        self.s.app.broadcast({"t": "fx", "kind": "collar", "id": n.id, "on": False, "pos": [round(v, 2) for v in n.pos]})
        self.s.push_inventory()
        self.s.notify("system", "The collar falls away as the field takes them - it's back in your pack.")
        return True

    def _set_down_plain(self, n, cell):
        """The field never took them (an error on the way in): set down beside the stand like a capsule release."""
        try:
            mgr = self.s.npcs
            now = mgr.now()
            n.d.pop("display", None)
            n.pos = self._set_down_spot(cell, n.yaw, exclude=n)
            n.vel = [0.0, 0.0, 0.0]
            n.on_ground = True
            n.fall_start = None
            caught = n.d.pop("capsule", None) or {}
            n.d["placed"] = {"t": now, "by": self.s.player.id, "how": "capsule", "from": caught.get("from")}
            SIT.mark(n)
            sm = mgr.index.get(n.id)
            if sm is not None:
                sm.pop("display", None)
                sm.pop("pinned", None)
            self.held_ids.discard(n.id)
            br = mgr.brains.get(n.id)
            if br is not None:
                br.switch(A.Disoriented(dur=mgr.rng.uniform(8.0, 14.0)), mgr)
        except Exception:
            errors.report("setting someone down beside a display stand", who=n.id)

    # ================================================================== holding
    def _rt(self, n, now):
        """n.disp_rt: the held person's transient state (never saved; made on first use, afresh on each activation)."""
        rt = getattr(n, "disp_rt", None)
        if rt is None:
            rt = n.disp_rt = {
                "mode": None, "mode_t": now, "re": 0.0, "sg": 0.0, "sa": 0.05, "fl": 0.0, "dz": 0.0, "ey": 1.0, "w": 0.0,
                "raw": 0.0, "felt": 0.0, "hf": 0.0, "acc": 0.0, "line_t": -1e9, "next_line": 4.0, "did": {}, "flinch_t": -1e9,
                "visitor": None, "kin": None, "far": False, "novel": -1e9, "despair_t": -1e9, "ko_until": None, "hmax": 0.0,
                "room_t": 0.0, "look_t": 0.0, "gesture_t": -1e9, "promised_t": None, "first": False, "cfg": None,
                "cfg_v": None, "watchers": {}, "ctl_t": -1e9, "pending": None, "pf": self._pf(n)}
        return rt

    def update_held(self, n, dt, gh, now):
        """The whole update of someone held in a field (NPCManager._update_npc_inner hands them here): the body first -
        stasis, the hold, the pin - then the mind, each piece of which may fail on its own without the body moving."""
        try:
            self._update_held(n, dt, now)
        except Exception:
            errors.report("someone held in a display stand", who=n.id)
            d = n.d.get("display")
            if d:
                self._pin(n, d)

    def _update_held(self, n, dt, now):
        mgr = self.s.npcs
        d = n.d["display"]
        if getattr(n, "disp_rt", None) is None:
            # the first update of this hold, or of this activation (a reload, back from the background): the record as
            # it came from the save made safe to use - and the field's light over anyone underdressed, whatever it says
            if not sane_record(d, now):
                return self._drop_damaged(n)
            if C.modesty_state(n.outfit) > SHEATH_EXPO:
                d["sheath"] = True
        rt = self._rt(n, now)
        at = d["at"]
        w = self.s.world
        bid = w.get(at[0], at[1], at[2])
        if bid is not None and bid != B.DISPLAY_STAND:
            return self.release(n, "gone")               # gone (and its chunk loaded: None tells nothing)
        tile = self.tile(at) if bid is not None else None
        if tile is not None and tile.get("occ") != n.id:
            if not tile.get("occ"):
                tile = self._claim(at, n, tile)
            else:
                return self.release(n, "gone")           # someone else's field
        if tile is not None and tile.get("v") != rt.get("cfg_v"):
            rt["cfg"], rt["cfg_v"] = clean_cfg(tile.get("cfg"))[0], tile.get("v")
            rt["room_t"] = 0.0                           # new settings: what the room allows them, looked at now
        cfg = rt.get("cfg") or dict(DEFAULTS)
        # 1. the body, held exactly as it is
        self._stasis(n, d, rt, dt, now)
        if self._hold(n, d, cfg, rt, dt):
            return self.release(n, "gone")               # walled in where the body is: the field gives way
        self._pin(n, d)
        rt["raw"], rt["felt"] = strain({"arm": d["arm"], "leg": d["leg"], "hip": d["hip"], "tilt": d["tilt"],
                                        "slack": cfg["slack"], "waist": cfg["waist"]}, rt.get("pf", 1.0))
        if rt["felt"] > d.get("peak", 0.0):
            d["peak"] = round(rt["felt"], 3)
        # 2. the mind goes on
        try:
            if now - d.get("last", now) > GAME_HOUR and not rt.get("first"):
                try:
                    DM.on_return(mgr, n, now - d["last"])       # back in the world after a long absence
                except Exception:
                    errors.report("the display field: coming back", who=n.id)
            rt["first"] = True
            n.preg = d.get("preg0", 0.0)
            n.mind.decay(dt)
            if int(now) % 5 == 0 and int(now - dt) % 5 != 0:
                flags = mgr._need_ctx(n)
                flags.update(threat=True, ordered=True, sitting=False, sleeping=False, private=False, leisure=False,
                             working=False, cold=False, wet=False)      # the field holds the body: no weather reaches it
                n.mind.tick_needs(5 * self.s.clock.scale / 50.0, flags)
                n.mind.intents.tick(now, 5 * self.s.clock.scale / 50.0)
            if now >= n.next_perceive:                   # the senses, as for anyone
                n.next_perceive = now + SIT.perceive_mod(n)[2]
                mgr._perceive(n, now)
                try:
                    SIT.update(mgr, n, now)
                except Exception:
                    errors.report("situation awareness", who=n.id)
                last = getattr(n, "soc_last", now)
                n.soc_last = now
                SOCIETY.update_company(mgr, n, max(0.0, min(5.0, now - last)))
                if now >= getattr(n, "next_observe", 0.0):
                    n.next_observe = now + 2.5
                    SOCIETY.observe(mgr, n, now)
            if n.body.sensations:                        # touched, hit: felt (nothing pulls them out of the field)
                sens, n.body.sensations = n.body.sensations, []
                for ev in sens:
                    mgr._feel(n, ev, now)
                    try:
                        DM.on_touch(mgr, n, ev, rt)
                    except Exception:
                        errors.report("the display field: a touch", who=n.id)
            rt["acc"] += dt
            if rt["acc"] >= 1.0:
                rt["pf"] = self._pf(n)
                try:
                    DM.tick(mgr, n, rt["acc"], cfg, rt, now)        # the feelings of the field, once a second
                except Exception:
                    errors.report("the display field: feelings", who=n.id)
                d["last"] = round(now, 1)
                rt["acc"] = 0.0
            br = mgr.brains.get(n.id)
            if br is not None and not n.body.unconscious:
                if mgr.engaged.get(n.id, 0) > now:
                    n.look = ("ent", self.s.player.id)  # talking with the player: the head turns to them
                if now >= n.next_think or br.interrupt:
                    n.next_think = now + mgr.rng.uniform(1.2, 2.5)
                    br.decide(mgr, force=bool(br.interrupt))
                    br.interrupt = None
                if not isinstance(br.current, A.Displayed) and n.d.get("display"):
                    self._start_action(n, d["at"])     # nothing else holds while they are held (see ai/brain.py)
                br.step(mgr, dt)
            elif n.body.unconscious:                     # out cold: hanging limp in the cuffs
                rt["mode"] = "limp"
                rt["sg"] = 0.0
                rt["ey"] = 0.0
                rt["sa"] = toward(rt["sa"], 1.0, 0.5 * dt)
                n.anim = "unconscious"
                n.look = None
            n.expression = n.mind.expression()
            try:
                DM.face(mgr, n, rt)
            except Exception:
                errors.report("the display field: the face", who=n.id)
        finally:
            if n.d.get("display") is d:
                self._pin(n, d)                          # whatever happened, the field holds them exactly
        if n.speech and now - n.speech_t > 6:
            n.speech = None

    def _stasis(self, n, d, rt, dt, now):
        """The body held exactly as it is: nothing wears down, bleeds out, heals or festers (no body.tick); pain follows
        the wounds (so a new hit shows); the field keeps them conscious - except for a heavy blow to the head, which
        leaves them out cold for a while; a pregnancy is paused."""
        b = n.body
        raw = sum(p["pain"] for p in b.parts.values()) / 3.0 + sum(0.15 for p in b.parts.values() if p.get("frac"))
        b.pain = clamp(raw)
        b.collapsed = False
        ko = rt.get("ko_until")
        if ko is not None:
            if now >= ko:
                rt["ko_until"] = None                   # coming round
                b.consciousness = max(b.consciousness, 0.6)
                b.unconscious = False
                rt["re"] = 0.0
            else:
                b.unconscious = True
        elif b.consciousness <= 0.25:
            rt["ko_until"] = now + random.uniform(KO_S[0], KO_S[1])     # knocked out (body.hit leaves exactly 0.25)
            b.unconscious = True
        else:
            b.unconscious = False
            if b.consciousness < 0.7:
                b.consciousness = min(0.7, b.consciousness + 0.01 * dt)
        bp = b.pregnant
        if bp and bp.get("t0") is not None and bp.get("due"):
            if "paused" not in bp:
                bp["paused"] = round(now, 1)            # a pregnancy begun while held (the admin op): paused from now
                d["preg0"] = round(self._preg_at(n, now), 4)
        elif d.get("preg0"):
            d["preg0"] = 0.0                             # ended while held (the admin op)

    def _hold(self, n, d, cfg, rt, dt):
        """The field's hold: the room limits (once a second), the ramps toward the settings, the turning.  True when
        the room is gone (walled in where the body is): the caller lets them go."""
        tt = self._tt()
        if tt >= rt.get("room_t", 0.0):
            rt["room_t"] = tt + 1.0
            if not d.get("sheath") and C.modesty_state(n.outfit) > SHEATH_EXPO:
                d["sheath"] = True                      # (never undone while held: the sheath goes with the field)
            lim = self._room(d["at"], body_height(n), cfg)
            if not lim["ok"]:
                return True
            if lim != d.get("lim"):
                d["lim"] = lim
                self._broadcast_state(tuple(d["at"]))   # display_state carries lim (the panel's limits)
        lim = d.get("lim") or NO_LIMIT
        d["arm"] = round(toward(d.get("arm", cfg["arm"]), min(cfg["arm"], lim["arm"]), RATES["arm"] * dt), 4)
        d["leg"] = round(toward(d.get("leg", cfg["leg"]), min(cfg["leg"], lim["leg"]), RATES["leg"] * dt), 4)
        d["hip"] = round(toward(d.get("hip", cfg["hip"]), cfg["hip"], RATES["hip"] * dt), 3)
        d["tilt"] = round(toward(d.get("tilt", 0.0), cfg["tilt"], RATES["tilt"] * dt), 3)
        d["h"] = round(toward(d.get("h", cfg["height"]), max(0.05, min(cfg["height"], lim["h"])), RATES["height"] * dt), 4)
        if abs(cfg["rot"]) > 0.05:
            want = -math.radians(cfg["rot"])            # + rot = clockwise from above = yaw decreasing
        else:
            rest = -math.radians(cfg["face"] + cfg["sway"] * math.sin(tt * math.tau / 8.0))
            want = max(-0.8, min(0.8, wrap(rest - n.yaw) * 1.5))      # ease round to the rest heading
        rt["w"] = toward(rt.get("w", 0.0), want, RATES["spin_acc"] * dt)
        n.yaw = wrap(n.yaw + rt["w"] * dt)
        d["spin"] = round(d.get("spin", 0.0) + dt if abs(rt["w"]) > 0.15 else max(0.0, d.get("spin", 0.0) - dt * 0.5), 2)
        return False

    def _pin(self, n, d):
        at = d["at"]
        n.pos = [at[0] + 0.5, at[1] + PLATE_H + d.get("h", 0.8), at[2] + 0.5]
        n.vel = [0.0, 0.0, 0.0]
        n.on_ground = True
        n.fall_start = None
        n.crouch = n.duck = False
        n.sitting = None
        n.sleeping = False

    def _col_span(self, n, d):
        """The cells (y0, y1) of an occupied field's column: from the stand's own cell to the column's top."""
        at = d["at"]
        top = at[1] + PLATE_H + d.get("h", 0.8) + self._top(n, d) + FIELD_PAD
        return int(at[1]), int(math.floor(top))

    def _col_of(self, n, d):
        """Add a field just occupied to the columns walkers are kept out of (two stands one above the other in the same
        column share one span)."""
        y0, y1 = self._col_span(n, d)
        k = (int(d["at"][0]), int(d["at"][2]))
        old = self._cols.get(k)
        if old is not None:
            y0, y1 = min(y0, old[0]), max(y1, old[1])
        self._cols[k] = (y0, y1)

    def _rebuild_cols(self):
        """The occupied fields' columns afresh, from the people held in the world (a new dict: a path search already
        under way keeps the one it started with)."""
        cols = {}
        for n in self.s.npcs.active.values():
            d = n.d.get("display") if n.alive else None
            if not d:
                continue
            y0, y1 = self._col_span(n, d)
            k = (int(d["at"][0]), int(d["at"][2]))
            old = cols.get(k)
            if old is not None:
                y0, y1 = min(y0, old[0]), max(y1, old[1])
            cols[k] = (y0, y1)
        self._cols = cols

    # ================================================================== the snapshot, sight, debug
    def snap(self, n):
        """The snapshot block for a held person (NPCManager.snapshots, 10 Hz)."""
        d = n.d.get("display") or {}
        rt = getattr(n, "disp_rt", None) or {}
        return {"at": list(d.get("at") or [0, 0, 0]), "m": rt.get("mode"), "st": _r3(rt.get("felt", 0.0)), "sg": _r3(rt.get("sg", 0.0)),
                "sa": _r3(rt.get("sa", 0.05)), "fl": _r3(rt.get("fl", 0.0)), "dz": _r3(rt.get("dz", 0.0)), "ey": _r3(rt.get("ey", 1.0)),
                "w": _r3(rt.get("w", 0.0)), "v": int(rt.get("cfg_v") or d.get("v") or 0),
                "cur": [_r3(d.get("arm", 0.0)), _r3(d.get("leg", 0.0)), _r3(d.get("hip", 0.0)), _r3(d.get("tilt", 0.0))],
                "sh": 1 if d.get("sheath") else 0, "fr": _r3(n.mind.emotions.get("fear", 0.0))}

    def transmit(self, viewer_id, target_id):
        """(k, light floor) for a sight line from viewer to target through a field: the veil and glare dim a held
        person's sight out and others' sight of them; the field lights the held (seen at night).  (1, 0) at once when
        neither is held."""
        h = self.held_ids
        if not h or (viewer_id not in h and target_id not in h):
            return 1.0, 0.0
        k = 1.0
        lf = 0.0
        for who in (viewer_id, target_id):
            if who in h:
                cfg = self._cfg_of(who)
                k *= clamp(1.0 - 0.75 * cfg["veil"] - 0.15 * max(0.0, cfg["glow"] - 0.6) / 0.4, 0.15, 1.0)
                if who == target_id:
                    lf = 0.35 + 0.4 * cfg["glow"]
        return k, lf

    def debug(self, n):
        """The F6 inspector / F10 view of someone held in a field."""
        d = n.d.get("display") or {}
        rt = getattr(n, "disp_rt", None) or {}
        now = self._now()
        return {"at": d.get("at"), "by": d.get("by"), "held": round(now - (d.get("t") or now), 1), "h": d.get("h"),
                "cur": [d.get("arm"), d.get("leg"), d.get("hip"), d.get("tilt")], "lim": d.get("lim"), "sheath": bool(d.get("sheath")),
                "mode": rt.get("mode"), "raw": _r3(rt.get("raw", 0.0)), "felt": _r3(rt.get("felt", 0.0)), "dz": _r3(rt.get("dz", 0.0)),
                "w": _r3(rt.get("w", 0.0)), "ko": rt.get("ko_until") is not None, "fat": d.get("fat"), "peak": d.get("peak"),
                "fpk": d.get("fpk"), "shown": d.get("shown"), "spin": d.get("spin"), "preg0": d.get("preg0")}

    # ================================================================== letting go - every path
    def _let_go_common(self, n, d, why, by=None):
        """What every way out shares: the record, the tile (if the cell is still a stand), the registry, the index, the
        held set, the occupied columns, the pregnancy shift.  Returns the stand's cell (None for a damaged record)."""
        mgr = self.s.npcs
        now = mgr.now()
        n.d.pop("display", None)
        cell = cell_of(d)
        if cell is not None:
            w = self.s.world
            if w.get(*cell) == B.DISPLAY_STAND:
                t = w.get_tile(*cell)
                if t is not None and t.get("type") == "display" and t.get("occ") == n.id:
                    self._set_tile(cell, self._bump(t, occ=None, name=None, since=None))
            st = self.stands.get(cell)
            if st is not None and st.get("occ") == n.id:
                st["occ"] = None
        sm = mgr.index.get(n.id)
        if sm is not None:
            sm.pop("display", None)
            sm.pop("pinned", None)            # (sync_record puts it back if a collar or a locked room still holds them)
        self.held_ids.discard(n.id)
        self.gather.pop(n.id, None)
        self._rebuild_cols()
        # the pregnancy picks up exactly where it paused
        bp = n.body.pregnant
        if bp and bp.get("t0") is not None and bp.get("due"):
            paused = _fnum(bp.pop("paused", d.get("t", now)), -1e12, 1e12, now)
            shift = max(0.0, now - paused)
            bp["t0"] = round(bp["t0"] + shift, 1)
            bp["due"] = round(bp["due"] + shift, 1)
            if sm is not None:
                sm["preg"] = bp
        elif bp:
            bp.pop("paused", None)
        rt = getattr(n, "disp_rt", None)
        if rt:
            rt["ko_until"] = None
        return cell

    def _drop_damaged(self, n):
        """A held record that can't be used (no cell to hold them at - a damaged or hand-edited save): they are simply
        let go where they are, on the nearest place to stand."""
        mgr = self.s.npcs
        try:
            self._let_go_common(n, n.d.get("display") or {}, "gone")
        except Exception:
            errors.report("letting go of a damaged display record", who=n.id)
            n.d.pop("display", None)
            self.held_ids.discard(n.id)
        n.disp_rt = None
        try:
            w = self.s.world
            c = nav.nearest_standable(w, int(math.floor(n.pos[0])), int(math.floor(n.pos[1])), int(math.floor(n.pos[2])), 3)
            if c is not None:
                n.pos = [c[0] + 0.5, (nav.surface(w, *c) or c[1]) + 0.01, c[2] + 0.5]
        except Exception:
            pass
        n.vel = [0.0, 0.0, 0.0]
        n.on_ground = True
        n.fall_start = None
        n.pose = None
        br = mgr.brains.get(n.id)
        if br is not None and isinstance(br.current, A.Displayed):
            br.finish(mgr, interrupted=True)
        try:
            mgr.sync_record(n)
        except Exception:
            errors.report("letting go of a damaged display record", who=n.id)
        return None

    def _set_down_spot(self, at, yaw, exclude=None):
        """Where someone let go is set down: a standable cell round the stand at the plate's level (ring 1, then ring 2;
        never the stand's own cell, never inside a living person), the one nearest the point 1.2 m out the way they
        face - the plate itself only if nothing else."""
        w = self.s.world
        mgr = self.s.npcs
        x, y, z = (int(v) for v in at)
        fx, fz = x + 0.5 - math.sin(yaw) * 1.2, z + 0.5 - math.cos(yaw) * 1.2

        def taken(c):
            for o in mgr.active.values():
                if o is exclude or not o.alive or o.d.get("display"):
                    continue
                if abs(o.pos[0] - (c[0] + 0.5)) < 0.8 and abs(o.pos[2] - (c[2] + 0.5)) < 0.8 and o.pos[1] - 0.1 < c[1] + 1 \
                        and o.pos[1] + 1.8 > c[1]:
                    return True
            return False
        for r in (1, 2):
            best = None
            for dy in (0, 1, -1):
                for dx in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        if max(abs(dx), abs(dz)) != r:
                            continue
                        c = (x + dx, y + dy, z + dz)
                        ok = nav.node_ok(w, *c)
                        if not ok or ok[1] < nav.STAND_H or taken(c):
                            continue
                        dd = (c[0] + 0.5 - fx) ** 2 + (c[2] + 0.5 - fz) ** 2 + abs(dy) * 0.5
                        if best is None or dd < best[0]:
                            best = (dd, c, ok[0])
            if best is not None:
                c = best[1]
                return [c[0] + 0.5, best[2] + 0.01, c[2] + 0.5]
        return [x + 0.5, y + PLATE_H + 0.01, z + 0.5]

    def release(self, n, why, by=None, conn=None, col=None):
        """Let an active person go: why "menu" (the panel's Release, the NPC menu), "broken" (the player broke the
        stand), "gone" (the stand removed some other way, found missing, walled in), "rescued" (by = the rescuer),
        "admin" (drag, teleport), "child" (made a child).  They are set down beside the plate, awake, and react
        (DM.on_release).  col: the stand's energy colour when the caller knows it (a removed stand's registry entry is
        gone by now).  Returns True if they were held."""
        d = n.d.get("display")
        if not d:
            return False
        cell = cell_of(d)
        if cell is None:
            self._drop_damaged(n)                         # (a damaged record: nowhere to set them down from)
            return True
        mgr = self.s.npcs
        now = mgr.now()
        held = now - _fnum(d.get("t"), -1e12, 1e12, now)
        col = col or self._color(cell)
        try:
            self._let_go_common(n, d, why, by)
        except Exception:
            errors.report("the display field letting go", who=n.id)
            n.d.pop("display", None)
            self.held_ids.discard(n.id)
            sm = mgr.index.get(n.id)
            if sm is not None:
                sm.pop("display", None)
                sm.pop("pinned", None)
        try:
            n.pos = self._set_down_spot(cell, n.yaw, exclude=n)
        except Exception:
            errors.report("the display field setting someone down", who=n.id)
            n.pos = [cell[0] + 0.5, cell[1] + PLATE_H + 0.01, cell[2] + 0.5]
        n.vel = [0.0, 0.0, 0.0]
        n.on_ground = True
        n.fall_start = None
        n.body.unconscious = False                        # they come round as the field lets go
        n.body.consciousness = max(n.body.consciousness, 0.6)
        n.sleeping = False
        n.sitting = None
        n.pose = None
        try:
            br = mgr.brains.get(n.id)
            if br is not None and br.current is not None:
                br.finish(mgr, interrupted=True)
            n.d["placed"] = {"t": now, "by": d.get("by"), "how": "display", "from": d.get("from")}
            SIT.mark(n)
            n.d["loc"] = {"kind": "street", "key": None}
            mgr.sync_record(n)
        except Exception:
            errors.report("the display field letting go", who=n.id)
        try:
            DM.on_release(mgr, n, why, by, held, d)
        except Exception:
            errors.report("the display field: after release", who=n.id)
        fx = {"t": "fx", "kind": "display_out", "id": n.id, "at": list(cell), "pos": [round(v, 2) for v in n.pos], "color": col,
              "why": why}
        self.s.app.broadcast(fx)
        first = n.d.get("first") or n.name
        text = {"menu": "You let %s down." % first, "broken": "The field collapses - %s drops free." % first,
                "rescued": "%s freed %s from the field." % (mgr.name_of(by), first),
                "gone": "The field is gone - %s drops free." % first}.get(why)
        if text:
            self._notify(conn, text, "system")
        return True

    def release_record(self, nid, why, cell=None):
        """Let go of someone held while they are in the background (their stand removed while they were away): the
        record on disk is let go and set down beside the stand (on the plate if its chunk isn't loaded), with the
        memory and the harm of it - their feelings come when they meet the world again.  cell: only if held there."""
        mgr = self.s.npcs
        if nid in mgr.active:
            n = mgr.active[nid]
            if n.d.get("display") and (cell is None or cell_of(n.d["display"]) == tuple(int(v) for v in cell)):
                return self.release(n, why)
            return False
        try:
            sm = mgr.index.get(nid)
            rec = mgr.load_record(nid)
            d = (rec or {}).get("display")
            if not d:
                if sm is not None:
                    sm.pop("display", None)
                    sm.pop("pinned", None)
                return False
            now = mgr.now()
            ok = sane_record(d, now)
            if cell is not None and (not ok or tuple(d["at"]) != tuple(int(v) for v in cell)):
                return False                              # (held somewhere else)
            n = NPC(rec)
            at = self._let_go_common(n, d, why, None)
            n.d.pop("ctx", None)                          # (what they were doing was hanging in the field)
            if at is not None:
                loaded = self.s.world.get(*at) is not None
                n.pos = self._set_down_spot(at, n.yaw) if loaded else [at[0] + 0.5, at[1] + PLATE_H + 0.01, at[2] + 0.5]
                n.d["placed"] = {"t": now, "by": d.get("by"), "how": "display", "from": d.get("from")}
                n.d["loc"] = {"kind": "street", "key": None}
                held = now - d["t"]
                n.mind.remember(now, "captive", "%s held me in a column of light on a metal stand %s, on show where anyone could see" % (
                    mgr.name_of(d.get("by")), held_words(held)), d.get("by"), [round(v) for v in n.pos], -0.85, 0.95,
                    tags=["captive", "display"])
                try:
                    sev = clamp(0.25 + min(0.4, held / (GAME_HOUR * 12) * 0.4) + d["peak"] * 0.25 + d["fpk"] * 0.2)
                    TR.add(n, "display", d.get("by"), sev, now, cue="display_stand")
                except Exception:
                    errors.report("the display field: trauma", who=nid)
            n.state = "background"
            mgr._write(n.to_json())
            if sm is not None:
                sm["pos"] = [round(v, 3) for v in n.pos]
                sm["pos_valid"] = True
                sm["loc"] = {"kind": "street", "key": None}
                sm.pop("resume", None)
                mgr._note_loose(nid, sm["pos"])
            return True
        except Exception:
            errors.report("letting go of someone held while away", who=nid)
            return False

    def _forget(self, n):
        """The last resort of a way out that failed: nothing anywhere says they are held any more."""
        n.d.pop("display", None)
        self.held_ids.discard(n.id)
        sm = self.s.npcs.index.get(n.id)
        if sm is not None:
            sm.pop("display", None)
            sm.pop("pinned", None)

    def release_for_capture(self, n):
        """J on the occupant (NPCManager.capture, after the canister-full check): straight from the field into a
        capsule - no set-down, no reaction but a private memory."""
        d = n.d.get("display")
        if not d:
            return
        try:
            now = self.s.npcs.now()
            col = self._color(d.get("at"))
            cell = self._let_go_common(n, d, "capture", None)
            n.mind.remember(now, "uncanny", "I was pulled out of the light into darkness", None, [round(v) for v in n.pos], -0.4, 0.8,
                            tags=["uncanny", "display", "capsule"])
            self.s.app.broadcast({"t": "fx", "kind": "display_out", "id": n.id, "at": list(cell) if cell else None,
                                  "pos": [round(v, 2) for v in n.pos], "color": col, "why": "capture"})
        except Exception:
            errors.report("the display field: into a capsule", who=n.id)
            self._forget(n)

    def release_dead(self, n):
        """Death in the field (NPCManager._death): the body falls from where it hangs onto the plate."""
        d = n.d.get("display")
        if not d:
            return
        try:
            col = self._color(d.get("at"))
            cell = self._let_go_common(n, d, "death", None)
            self.s.app.broadcast({"t": "fx", "kind": "display_out", "id": n.id, "at": list(cell) if cell else None,
                                  "pos": [round(v, 2) for v in n.pos], "color": col, "why": "death"})
        except Exception:
            errors.report("the display field: a death", who=n.id)
            self._forget(n)

    # ================================================================== settings: the panel's messages
    def open_menu(self, conn, x, y, z):
        """Right-click (E, X) on the plate, or the held person's "Field settings": the panel."""
        try:
            cell = (int(x), int(y), int(z))
            tile = self.tile(cell)
            if tile is None:
                return
            mgr = self.s.npcs
            p = self.s.player
            now = self._now()
            cfg = clean_cfg(tile.get("cfg"))[0]
            occ = tile.get("occ")
            n = mgr.active.get(occ) if occ else None
            if n is not None and n.d.get("display"):
                lim = n.d["display"].get("lim") or self._room(cell, body_height(n), cfg)
                pf = self._pf(n)
                name = n.name
            else:
                lim = self._room(cell, 1.75, cfg)
                pf = 1.0
                sm = mgr.index.get(occ) if occ else None
                name = sm.get("name") if sm else None
            since = tile.get("since")
            self.s.send(conn, {"t": "display_open", "pos": list(cell), "cfg": cfg, "v": int(tile.get("v") or 0), "occ": occ,
                               "name": name, "since": since, "held_for": round(now - since, 1) if since is not None else 0.0,
                               "pf": round(pf, 3), "lim": lim, "cool": round(max(0.0, (tile.get("cool") or 0.0) - now), 1),
                               "presets": self.preset_list(), "creative": p.gamemode == "creative", "can_release": bool(occ)})
            self.menu_at = cell
        except Exception:
            errors.report("opening a display stand's panel")

    def preset_list(self):
        """The presets the panel offers: the built-in ones (read-only; their cfg is the patch they apply) and the
        player's own (a whole cfg each)."""
        out = [{"name": k, "builtin": True, "cfg": dict(BUILTIN_PRESETS[k])} for k in BUILTIN_ORDER]
        mine = getattr(self.s.player, "display_presets", None) or {}
        out += [{"name": k, "builtin": False, "cfg": v} for k, v in sorted(mine.items())]
        return out

    def on_message(self, conn, msg):
        t = msg.get("t")
        if t not in MSGS:
            return False
        try:
            if self.s.player.body.alive:
                self._message(conn, t, msg)
        except Exception:
            errors.report("a %s message" % t)
        return True

    def _reach(self, cell, r=MENU_REACH):
        return self.s._reach_ok(cell[0], cell[1], cell[2], r)

    def _message(self, conn, t, msg):
        p = self.s.player
        mgr = self.s.npcs
        if t == "display_close":
            self.menu_at = None
            return
        if t == "display_preset":
            op = msg.get("op")
            name = DC.preset_name(msg.get("name"))
            if name is None:
                return self._notify(conn, "A preset needs a name (1-24 letters).")
            presets = p.display_presets
            if op == "delete":
                if name in BUILTIN_PRESETS:
                    return self._notify(conn, "The built-in presets can't be deleted.")
                presets.pop(name, None)
                return self.s.send(conn, {"t": "display_presets", "list": self.preset_list()})
            cell = self._cell(msg)
            if cell is None or not self.is_stand(cell) or not self._reach(cell):
                return
            tile = self.tile(cell)
            if op == "save":
                if name in BUILTIN_PRESETS:
                    return self._notify(conn, "That name belongs to a built-in preset.")
                if name not in presets and len(presets) >= PRESET_MAX:
                    return self._notify(conn, "You can keep %d presets." % PRESET_MAX)
                presets[name] = clean_cfg(tile.get("cfg"))[0]
                self._notify(conn, "Preset \"%s\" saved." % name, "system")
                return self.s.send(conn, {"t": "display_presets", "list": self.preset_list()})
            if op == "load":
                pre = BUILTIN_PRESETS.get(name) or presets.get(name)
                if pre is None:
                    return self._notify(conn, "There's no preset called \"%s\"." % name)
                cur = clean_cfg(tile.get("cfg"))[0]
                patch = dict(pre)
                patch["face"] = cur["face"]                  # the stand keeps its facing
                self._apply_cfg(cell, patch, True, p.id)
            return
        cell = self._cell(msg)
        if cell is None or not self.is_stand(cell) or not self._reach(cell):
            return
        if t == "display_cfg":
            patch = msg.get("cfg")
            if not isinstance(patch, dict) or len(patch) > CFG_KEYS_MAX:
                return
            final = bool(msg.get("final"))
            tt = self._tt()
            b = self.bucket.get(cell)
            if b is None:
                b = self.bucket[cell] = [BUCKET_BURST, tt]
            b[0] = min(BUCKET_BURST, b[0] + (tt - b[1]) * BUCKET_RATE)
            b[1] = tt
            pend = self.pending.get(cell)
            if b[0] >= 1.0 and pend is None:
                b[0] -= 1.0
                self._apply_cfg(cell, patch, final, p.id)
            else:
                # over the rate: the newest patch waits (merged over any waiting one) and step() applies it
                if pend is None:
                    pend = self.pending[cell] = {"patch": {}, "final": False, "by": p.id}
                pend["patch"].update({k: patch[k] for k in DC.KEYS if k in patch})
                pend["final"] = pend["final"] or final
            return
        if t == "display_reset":
            tile = self.tile(cell)
            cur = clean_cfg(tile.get("cfg"))[0]
            self.pending.pop(cell, None)
            return self._apply_cfg(cell, dict(DEFAULTS, face=cur["face"]), True, p.id)
        if t == "display_release":
            tile = self.tile(cell)
            occ = tile.get("occ")
            if not occ:
                return self._notify(conn, "Nobody is held in this field.")
            n = mgr.active.get(occ)
            if n is not None and n.d.get("display"):
                return self.release(n, "menu", by=p.id, conn=conn)
            return self.release_record(occ, "menu", cell=cell)

    def _apply_cfg(self, cell, patch, final, by=None):
        """Apply a settings patch to the stand (cleaned onto its settings); a change is stored copy-on-write, its version
        moved on and sent to every browser; the held person's reaction is gathered (a dragged slider is one change)."""
        tile = self.tile(cell)
        if tile is None:
            return False
        old = clean_cfg(tile.get("cfg"))[0]
        cfg, changed = clean_cfg(patch, base=old)
        mgr = self.s.npcs
        occ = tile.get("occ")
        n = mgr.active.get(occ) if occ else None
        held = n is not None and bool(n.d.get("display"))
        if not changed:
            if final and held and n.id in self.gather:
                self.gather[n.id]["final"] = True
            return False
        self._set_tile(cell, self._bump(tile, cfg=cfg))
        if held:
            g = self.gather.get(n.id)
            if g is None:
                g = self.gather[n.id] = {"old": old, "t": self._tt(), "final": False, "by": by}
            g["t"] = self._tt()
            g["final"] = g["final"] or bool(final)
            g["by"] = by
        return True

    # ================================================================== rescue plumbing
    def rescue_target(self, n):
        """(captive id, stand cell, spot beside it) for a would-be rescuer, or None: held people they heard calling for
        help in the last 120 s or can see within 24 m, whose field is not recovering, with a spot beside it within 40 m -
        the nearest."""
        if not self.held_ids or n.age < 16 or not n.alive or n.d.get("display"):
            return None
        mgr = self.s.npcs
        now = mgr.now()
        cands = set()
        for cid, h in list((n.d.get("help_heard") or {}).items()):
            try:
                if now - h[3] <= 120.0:
                    cands.add(cid)
            except (TypeError, IndexError):
                continue
        for pc in n.percepts:
            if pc.get("kind") == "person" and pc.get("dist", 99) < 24 and pc.get("id") in self.held_ids:
                cands.add(pc["id"])
        best = None
        for cid in cands:
            c = mgr.active.get(cid)
            if c is None or c is n or not c.alive or not c.d.get("display"):
                continue
            cell = tuple(int(v) for v in c.d["display"]["at"])
            tile = self.tile(cell, create=False)
            if tile is None or (tile.get("cool") or 0.0) > now:
                continue
            spot = self.field_spot(n, cell)
            if spot is None:
                continue
            dd = math.dist((spot[0] + 0.5, spot[1], spot[2] + 0.5), n.pos)
            if dd > 40.0:
                continue
            if best is None or dd < best[0]:
                best = (dd, (cid, list(cell), spot))
        return best[1] if best else None

    def field_spot(self, n, cell):
        """Where a rescuer stands to pry at a stand: the nearest standable cell next to it (feet cell [x, y, z])."""
        w = self.s.world
        x, y, z = (int(v) for v in cell)
        best = None
        for dy in (0, 1, -1):
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    if not (dx or dz):
                        continue
                    c = (x + dx, y + dy, z + dz)
                    ok = nav.node_ok(w, *c)
                    if not ok or ok[1] < nav.STAND_H:
                        continue
                    dd = math.dist((c[0] + 0.5, ok[0], c[2] + 0.5), n.pos)
                    if best is None or dd < best[0]:
                        best = (dd, list(c))
        return best[1] if best else None

    def tamper(self, rescuer, cell):
        """A rescuer prying at the plate (once a second): sparks, a bang - and hope for the one held."""
        try:
            cell = tuple(int(v) for v in cell)
            mgr = self.s.npcs
            self.s.app.broadcast({"t": "fx", "kind": "display_tamper", "at": list(cell), "by": rescuer.id})
            mgr.hear_noise((cell[0] + 0.5, cell[1] + 0.3, cell[2] + 0.5), 0.5, "bang", rescuer.id)
            tile = self.tile(cell, create=False)
            occ = mgr.active.get(tile.get("occ")) if tile and tile.get("occ") else None
            if occ is not None and occ.d.get("display"):
                now = mgr.now()
                occ.mind.feel("hope", 0.12, rescuer.id, "someone is trying to get me out", None, now)
                rt = self._rt(occ, now)
                if now - rt.get("line_t", -1e9) > 6.0:
                    rt["line_t"] = now
                    mgr.say(occ, DL.pick(mgr, "rescue_hope", occ))
        except Exception:
            errors.report("someone prying at a display stand", who=getattr(rescuer, "id", None))

    def free(self, rescuer, cell):
        """The rescuer's work is done: the field fails (it recovers after COOL_S) and the person drops free."""
        try:
            cell = tuple(int(v) for v in cell)
            tile = self.tile(cell, create=False)
            if tile is None or not tile.get("occ"):
                return False
            now = self._now()
            occ = tile["occ"]
            self._set_tile(cell, self._bump(tile, cool=round(now + COOL_S, 1)))
            n = self.s.npcs.active.get(occ)
            if n is not None and n.d.get("display"):
                return self.release(n, "rescued", by=rescuer.id)
            return self.release_record(occ, "rescued", cell=cell)
        except Exception:
            errors.report("freeing someone from a display stand", who=getattr(rescuer, "id", None))
            return False

    # ================================================================== conversation
    def chat_act(self, n, act):
        """What a held person can do of what was agreed in conversation (NPCManager._chat_act): nothing that moves the
        body (they try: a short struggle in the cuffs), a cry, a nod or a laugh."""
        now = self._now()
        rt = self._rt(n, now)
        if act in ("follow", "stop_following", "wait_here", "leave", "go_home", "dance", "sit_down", "flee"):
            rt["sg"] = max(rt.get("sg", 0.0), 0.6)
            rt["fl"] = max(rt.get("fl", 0.0), 0.6)
            return "none"
        if act == "attack":
            rt["mode"] = "struggle"
            rt["mode_t"] = now
            rt["re"] = now + 5.0
            rt["sg"] = 1.0
            rt["fl"] = 1.0
            n.mind.feel("anger", 0.2, self.s.player.id, "I can't even lift a hand against them", None, now)
            return "none"
        if act == "cry":
            rt["mode"] = "despair"
            rt["mode_t"] = now
            rt["re"] = now + 9.0
            return "cry"
        if act in ("nod", "laugh"):
            n.anim = "nod" if act == "nod" else "clap"
            rt["gesture_t"] = now + 1.5
            return act
        return "none"

    # ================================================================== the step
    def step(self, dt):
        try:
            self._step(dt)
        except Exception:
            errors.report("the display stands")

    def _step(self, dt):
        mgr = self.s.npcs
        tt = self._tt()
        now = self._now()
        # settings waiting behind the rate limit (<= 10 Hz)
        if self.pending and tt - self._tp >= 0.1:
            self._tp = tt
            for cell, pend in list(self.pending.items()):
                self.pending.pop(cell, None)
                try:
                    self._apply_cfg(cell, pend["patch"], pend["final"], pend.get("by"))
                except Exception:
                    errors.report("a display stand's settings")
        # gathered reactions: a change is felt once (on "final", or when it has rested)
        if self.gather:
            for nid, g in list(self.gather.items()):
                if not (g.get("final") or tt - g.get("t", tt) >= GATHER_S):
                    continue
                self.gather.pop(nid, None)
                n = mgr.active.get(nid)
                if n is None or not n.d.get("display"):
                    continue
                tile = self.tile(n.d["display"]["at"], create=False)
                new = clean_cfg(tile.get("cfg"))[0] if tile is not None else self._cfg_of(nid)
                try:
                    DM.on_cfg_change(mgr, n, g["old"], new, g.get("by"))
                except Exception:
                    errors.report("the display field: a settings change", who=nid)
        # stands removed without break_block: their item is owed (never lost, never doubled)
        if self._lost:
            for cell, (tick, cause) in list(self._lost.items()):
                if tick >= self.s.tick_n:
                    continue
                self._lost.pop(cell, None)
                if not untracked(cause):
                    self.s.entities.drop(I.make("b:display_stand"), (cell[0] + 0.5, cell[1] + 0.3, cell[2] + 0.5))
        # nobody stands inside an occupied field
        if self._cols:
            self._push_walkers(dt)
        if tt - self._t1 >= 1.0:
            self._t1 = tt
            ids = {nid for nid, n in mgr.active.items() if n.alive and n.d.get("display")}
            self.held_ids.intersection_update(ids)          # (in place: the same set object as NPCManager.displayed)
            self.held_ids.update(ids)
            self._rebuild_cols()
        if tt - self._t2 >= 2.0:
            self._t2 = tt
            try:
                self._onlookers(now)
            except Exception:
                errors.report("people noticing a display stand")
        if tt - self._t5 >= 5.0:
            self._t5 = tt
            self._trauma_step(now)

    def _push_walkers(self, dt):
        """Anyone (but the held) whose feet are inside an occupied field's column is moved out along the radius.  Each
        person is looked up against the (at most four) columns whose axis could be within reach - the cost does not
        grow with the number of stands."""
        cols = self._cols
        if not cols:
            return
        mgr = self.s.npcs
        w = self.s.world
        xs = [k[0] for k in cols]
        zs = [k[1] for k in cols]
        bx0, bx1, bz0, bz1 = min(xs) - 1.0, max(xs) + 2.0, min(zs) - 1.0, max(zs) + 2.0
        for o in list(mgr.active.values()):
            ox, oz = o.pos[0], o.pos[2]
            if not (bx0 < ox < bx1 and bz0 < oz < bz1):
                continue
            if not o.alive or o.sitting or o.sleeping or o.d.get("display"):
                continue
            x0, z0 = int(math.floor(ox - 0.5)), int(math.floor(oz - 0.5))
            for cx in (x0, x0 + 1):
                for cz in (z0, z0 + 1):
                    span = cols.get((cx, cz))
                    if span is None or not (span[0] - 0.5 <= o.pos[1] <= span[1] + 0.5):
                        continue
                    dx, dz = ox - (cx + 0.5), oz - (cz + 0.5)
                    r = math.hypot(dx, dz)
                    if r >= PUSH_R:
                        continue
                    if r < 1e-3:
                        a = (sum(ord(ch) for ch in o.id) * 37 % 628) / 100.0      # (deterministic: a person right on the axis)
                        dx, dz, r = math.cos(a), math.sin(a), 1.0
                    vel = [dx / r * 1.6, 0.0, dz / r * 1.6]
                    np_, nv, og, hit = nav.move_entity(w, o.pos, vel, dt)
                    if og or not o.on_ground:
                        o.pos = [np_[0], np_[1], np_[2]]
                    break
                else:
                    continue
                break

    def _onlookers(self, now):
        """Every 2 s: people who come across a stand - empty or not - within 12 m with a clear line to its plate, and
        haven't looked it over in the last game day: the curious want a closer look (n.d["device_nudge"], taken up by
        the mind), the wary are uneasy, and it becomes something to talk about."""
        if not self.stands:
            return
        mgr = self.s.npcs
        w = self.s.world
        people = [n for n in mgr.active.values() if n.alive and not n.sleeping and not n.body.unconscious and not n.d.get("display")]
        if not people:
            return
        for cell, st in list(self.stands.items()):
            if w.get(*cell) != B.DISPLAY_STAND:
                continue
            key = "%d,%d,%d" % cell
            plate = (cell[0] + 0.5, cell[1] + PLATE_H + 0.05, cell[2] + 0.5)
            for n in people:
                if abs(n.pos[0] - plate[0]) > ONLOOK_R or abs(n.pos[2] - plate[2]) > ONLOOK_R or math.dist(n.pos, plate) > ONLOOK_R:
                    continue
                seen = n.d.setdefault("seen_device", {})
                if now - seen.get(key, -1e9) < GAME_DAY:
                    continue
                eye = (n.pos[0], n.pos[1] + (1.25 if n.crouch else 1.62), n.pos[2])
                if P.raycast_visibility(w, eye, plate) <= 0.4:
                    continue
                seen[key] = now
                if len(seen) > 16:
                    for k in sorted(seen, key=seen.get)[:len(seen) - 16]:
                        seen.pop(k, None)
                tg = n.tags
                if tg.get("curious", 0) + tg.get("intellectual", 0) > 0.5 and n.age >= 6:
                    n.d["device_nudge"] = [list(cell), now]
                if max(tg.get("cautious", 0), tg.get("anxious", 0), tg.get("pious", 0)) > 0.5:
                    n.mind.approach("anxiety", 0.15, 0.2, None, "that strange glowing plate", None, now)
                    if n.age >= 6 and mgr.rng.random() < 0.3 and not n.speech:
                        mgr.say(n, DL.pick(mgr, "device_wary", n))
                n.mind.remember(now, "noticed", "There's a strange glowing plate in %s" % mgr.place_desc(n), None, list(cell), -0.1, 0.35,
                                tags=["display", "device"])

    def _trauma_step(self, now):
        """Every 5 s: the shared trauma model's fading, nightmares and flashbacks for active people with a record - and
        their unease near a Display Stand."""
        mgr = self.s.npcs
        w = self.s.world
        cells = [c for c in self.stands if w.get(*c) == B.DISPLAY_STAND]
        for n in list(mgr.active.values()):
            if not n.alive or not n.d.get("trauma"):
                continue
            try:
                TR.tick(mgr, n, now)
                if cells and not n.d.get("display"):
                    eye = (n.pos[0], n.pos[1] + 1.62, n.pos[2])
                    near = [c for c in cells if math.dist(n.pos, (c[0] + 0.5, c[1], c[2] + 0.5)) < NEAR_DEVICE_R
                            and P.raycast_visibility(w, eye, (c[0] + 0.5, c[1] + PLATE_H + 0.05, c[2] + 0.5)) > 0.4]
                    if near:
                        TR.near_device(mgr, n, now, list(min(near, key=lambda c: math.dist(n.pos, c))))
            except Exception:
                errors.report("trauma", who=n.id)

    # ================================================================== joining
    def on_join(self, conn):
        try:
            self.check()
        except Exception:
            errors.report("checking the display stands")
        self.s.send(conn, {"t": "display_presets", "list": self.preset_list()})
        p = self.s.player
        if getattr(p, "granted_stand", False):
            p.granted_stand = False
            self.s.send(conn, {"t": "notify", "kind": "system", "text": "A new device has turned up in your pack: an NPC Display Stand."})
