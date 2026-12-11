"""The shared trauma model: lasting harm from captivity, read by the brain (avoidance), perception (flashbacks at the
sight of whoever did it, unease near the device), sleep (nightmares) and the LLM persona - and eased by time and by
kindness from others.

It is fed ONLY by the NPC Display Stand: exposure while someone is held in a field (ai/display_mind.py, every second)
and add() when they are let go (display_mind.on_release, or sim/display.py release_record for someone let go while
in the background).  The API is general - a kind, who did it, a severity - so other forms of captivity could plug in
later (KINDS names them), but the collar, the chain on a hook, being locked in and the capsule do not feed it, and
their own speech and behaviour are untouched.  Everything here acts only above thresholds and only for someone with
a record, so nobody who was never held in a field is affected at all.

    n.d["trauma"] = {"ev": [{"k": kind, "by": id, "s": 0..0.95, "t": last change, "t0": first, "cue": str, "open": bool}]
                     (<= 8, the strongest kept), "fl": {by: last flashback t}, "nm": last nightmare t,
                     "av": last avoidance t, "dv": last unease near a device t, "tl": last tick t}
"""
import math
import random

from ..core.rng import clamp
from ..life.memory import GAME_HOUR, GAME_DAY
from . import actions as A
from . import display_lines as DL

KINDS = {"display": "the light", "collar": "the collar", "chained": "the chain on the wall", "locked": "being locked in",
         "capsule": "the dark"}
# what was done to them, as the persona tells it (and as they think of whoever did it)
DID = {"display": "held you in a column of light on a metal stand", "collar": "kept you on a chain", "chained": "kept you chained to a wall",
       "locked": "locked you in", "capsule": "pulled you into the dark"}
THEY_DID = {"display": "held me in that column of light", "collar": "put the collar on me", "chained": "chained me to the wall",
            "locked": "locked me in", "capsule": "pulled me into the dark"}
HALF = 72 * GAME_HOUR                     # a trauma halves in about three game days with nothing helping
MAX_EV = 8
CAP = 0.95
FLASH_S = 600.0                           # at most one flashback per person who did it in this long (clock s)
NEAR_S = 600.0                            # at most one bout of unease near a device in this long
AVOID_S = 120.0                           # avoidance offered at most this often
MERGE_S = GAME_DAY                        # the same harm by the same person within this merges into one event


def _rec(n, create=False):
    """The person's record (made safe to use: a hand-edited or damaged save reads as none)."""
    rec = n.d.get("trauma")
    if not isinstance(rec, dict) or not isinstance(rec.get("ev"), list):
        if not create:
            return None
        rec = n.d["trauma"] = {"ev": [], "fl": {}, "nm": None, "av": None, "dv": None, "tl": None}
    if not isinstance(rec.get("fl"), dict):
        rec["fl"] = {}
    rec["ev"] = [e for e in rec["ev"] if isinstance(e, dict) and isinstance(e.get("s"), (int, float)) and math.isfinite(e["s"])]
    return rec


def _f(v, d=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return d
    return v if math.isfinite(v) else d


def _trim(rec):
    rec["ev"] = [e for e in rec["ev"] if e["s"] >= 0.02 or e.get("open")]
    if len(rec["ev"]) > MAX_EV:
        rec["ev"].sort(key=lambda e: (bool(e.get("open")), e["s"]), reverse=True)
        del rec["ev"][MAX_EV:]


def _find(rec, kind, by, now, open_only=False):
    for e in rec["ev"]:
        if e.get("k") == kind and e.get("by") == by:
            if e.get("open") or (not open_only and now - _f(e.get("t"), now) < MERGE_S):
                return e
    return None


# ---------------------------------------------------------------------------------------------- feeding it
def add(n, kind, by, sev, now, cue=None):
    """A harm of this kind done by `by`, of severity sev 0..1 - merged with the same kind and person within a game day
    (or with the one still going on): s = 1 - (1 - a)(1 - b), never above 0.95.  Data only: no memory, feeling or
    action at the moment of adding - what it does comes later, gated by how strong it is."""
    rec = _rec(n, create=True)
    sev = clamp(_f(sev), 0.0, CAP)
    e = _find(rec, kind, by, now)
    if e is None:
        e = {"k": kind, "by": by, "s": round(sev, 4), "t": round(now, 1), "t0": round(now, 1), "cue": cue}
        rec["ev"].append(e)
    else:
        e["s"] = round(min(CAP, 1.0 - (1.0 - _f(e["s"])) * (1.0 - sev)), 4)
        e["t"] = round(now, 1)
        e["cue"] = cue or e.get("cue")
    e.pop("open", None)                   # whatever was going on is over
    if rec.get("tl") is None:
        rec["tl"] = round(now, 1)
    _trim(rec)
    return e


def exposure(n, kind, by, k, dt_clock, now):
    """While it goes on (held in a field): the open event - made at 0.05 when it begins - grows by k * dt / 1800."""
    rec = _rec(n, create=True)
    e = _find(rec, kind, by, now, open_only=True)
    if e is None:
        e = {"k": kind, "by": by, "s": 0.05, "t": round(now, 1), "t0": round(now, 1), "cue": None, "open": True}
        rec["ev"].append(e)
    e["s"] = round(min(CAP, _f(e["s"]) + max(0.0, _f(k)) * max(0.0, _f(dt_clock)) / 1800.0), 4)
    e["t"] = round(now, 1)
    if rec.get("tl") is None:
        rec["tl"] = round(now, 1)
    _trim(rec)
    return e


def bump(n, kind, by, amount, now):
    """A sharp moment while it goes on (a blow while held): the open event jumps by amount."""
    rec = _rec(n, create=True)
    e = _find(rec, kind, by, now, open_only=True) or exposure(n, kind, by, 0.0, 0.0, now)
    e["s"] = round(min(CAP, _f(e["s"]) + max(0.0, _f(amount))), 4)
    return e


def level(n, kind=None, by=None):
    """The strongest matching severity (0 if none)."""
    rec = _rec(n)
    if rec is None:
        return 0.0
    best = 0.0
    for e in rec["ev"]:
        if (kind is None or e.get("k") == kind) and (by is None or e.get("by") == by):
            best = max(best, _f(e["s"]))
    return best


def strongest(n, closed=True):
    """The strongest event (closed ones only by default: what is over and still haunts them), or None."""
    rec = _rec(n)
    if rec is None:
        return None
    evs = [e for e in rec["ev"] if not (closed and e.get("open"))]
    return max(evs, key=lambda e: e["s"]) if evs else None


# ---------------------------------------------------------------------------------------------- what it does
def _resilience(n):
    t, s = n.tags, n.stats
    return clamp(0.5 + t.get("calm", 0) * 0.3 + t.get("cheerful", 0) * 0.3 + s.get("willpower", 0.5) * 0.3 - t.get("anxious", 0) * 0.4,
                 0.1, 1.2)


def _loved_near(n):
    """Family or a partner right beside them (seen, within 4 m)."""
    for pc in n.percepts or ():
        if pc.get("kind") == "person" and pc.get("dist", 99) < 4.0:
            r = n.mind.rel.get(pc.get("id")) or {}
            if r.get("kin") or r.get("romance", 0) > 0.5:
                return True
    return False


def tick(mgr, n, now):
    """Every 5 s for active people with a record (DisplayStands.step): fading (the time in the background counts:
    dt runs from the last tick), nightmares while asleep, flashbacks at the sight of whoever did it."""
    rec = _rec(n)
    if rec is None:
        return
    last = rec.get("tl")
    dt = max(0.0, now - _f(last, now)) if last is not None else 0.0
    rec["tl"] = round(now, 1)
    held = bool(n.d.get("display"))
    if not held:
        for e in rec["ev"]:
            e.pop("open", None)           # let go some way that didn't close it (a capsule, death): it is over
    if dt > 0 and not held:
        hl = HALF * (1.3 - 0.6 * _resilience(n))
        if _loved_near(n) or n.mind.needs.get("social", 0.5) > 0.7:
            hl *= 0.6                      # company and the people who love them help it fade
        f = 0.5 ** (dt / max(1.0, hl))
        for e in rec["ev"]:
            e["s"] = round(_f(e["s"]) * f, 4)
        _trim(rec)
    if held or not rec["ev"]:
        return
    lvl = max(_f(e["s"]) for e in rec["ev"])
    ev = max(rec["ev"], key=lambda e: e["s"])
    m = n.mind
    if n.sleeping:
        # a nightmare now and then (never more than one in half a game day): fear that stays below what would wake them
        if lvl > 0.3 and now - _f(rec.get("nm"), -1e9) > GAME_DAY / 2 and random.random() < 0.15:
            rec["nm"] = round(now, 1)
            cue = KINDS.get(ev.get("k"), "it")
            cur = m.emotions.get("fear", 0.0)
            if cur < 0.5:
                m.feel("fear", min(0.25 * lvl, 0.5 - cur), ev.get("by"), "a nightmare about %s" % cue, None, now)
            m.remember(now, "dream", "I dreamt of %s" % cue, ev.get("by"), [round(v) for v in n.pos], -0.3, 0.3, tags=["private", "trauma"])
            m.think(now, "...%s again. Only a dream." % cue)
        return
    if n.body.unconscious:
        return
    aware = n.d.get("aware") or {}
    for e in sorted(rec["ev"], key=lambda e: -e["s"]):
        by = e.get("by")
        s = _f(e["s"])
        if s <= 0.2 or not by or aware.get(by, 0.0) < 0.6 or now - _f(rec["fl"].get(by), -1e9) < FLASH_S:
            continue
        rec["fl"][by] = round(now, 1)
        if len(rec["fl"]) > 12:
            for k in sorted(rec["fl"], key=lambda k: rec["fl"][k])[:4]:
                rec["fl"].pop(k, None)
        did = THEY_DID.get(e.get("k"), "did that to me")
        m.approach("fear", s * 0.45, 0.3, by, "it's them - the one who %s" % did, None, now)
        m.approach("anxiety", s * 0.35, 0.3, by, "it's them - the one who %s" % did, None, now)
        m.think(now, "Not them... not again.")
        if s > 0.4 and n.age >= 6 and random.random() < 0.4 and not n.speech:
            mgr.say(n, DL.pick(mgr, "flashback", n))
        break


def near_device(mgr, n, now, stand_cell):
    """Every 5 s for someone with a record within 10 m of a Display Stand they can see (DisplayStands.step): someone
    who was held in a field can't look at one without it coming back (at most once in ten minutes)."""
    rec = _rec(n)
    if rec is None or n.d.get("display") or n.sleeping or n.body.unconscious:
        return
    s = 0.0
    for e in rec["ev"]:
        if e.get("k") == "display" and not e.get("open"):
            s = max(s, _f(e["s"]))
    if s <= 0.2 or now - _f(rec.get("dv"), -1e9) < NEAR_S:
        return
    rec["dv"] = round(now, 1)
    m = n.mind
    m.approach("anxiety", s * 0.4, 0.3, None, "that device... the light", None, now)
    m.approach("fear", s * 0.25, 0.3, None, "that device... the light", None, now)
    m.think(now, "Don't look at it. Don't.")


def candidates(ctx, n, add):
    """Brain candidates: keep away from the one who did it (a strong trauma, them within 6 m; at most every 120 s)."""
    rec = _rec(n)
    if rec is None or not rec["ev"] or n.d.get("display") or n.d.get("collar") or n.sleeping or n.body.unconscious:
        return
    now = ctx.now()
    if now - _f(rec.get("av"), -1e9) < AVOID_S:
        return
    for e in sorted(rec["ev"], key=lambda e: -e["s"]):
        s = _f(e["s"])
        by = e.get("by")
        if s <= 0.55 or not by or e.get("open"):
            continue
        p = ctx.known_pos(n, by, 6.0)
        if p is not None and math.dist(p, n.pos) < 6.0:
            rec["av"] = round(now, 1)
            add(1.0 + s * 0.6, A.Flee, "I can't be near them", threat=by)
            return


def _when(secs):
    h = secs / GAME_HOUR
    if h < 2:
        return "a little while ago"
    if h < 20:
        return "hours ago"
    if h < 48:
        return "yesterday"
    return "days ago"


def persona(n, ctx):
    """What the LLM persona is told ('' below level 0.2): the strongest harm that is over and still haunts them."""
    rec = _rec(n)
    if rec is None:
        return ""
    e = strongest(n)
    if e is None or _f(e["s"]) <= 0.2:
        return ""
    by = e.get("by")
    who = ctx.name_of(by) if by and hasattr(ctx, "name_of") else "someone"
    now = ctx.now() if hasattr(ctx, "now") else _f(e.get("t"))
    out = " Something terrible happened to you: %s %s %s. It still haunts you" % (
        who, DID.get(e.get("k"), "hurt you"), _when(max(0.0, now - _f(e.get("t"), now))))
    if rec.get("nm") is not None:
        out += " - nightmares"
    if _f(e["s"]) > 0.4 or (by and by in rec["fl"]):
        out += " - you flinch at the sight of them"
    return out + "."


def kindness(n, giver_id, amount):
    """Kindness from someone else eases every event they did not cause (a gift: s * 0.95)."""
    rec = _rec(n)
    if rec is None:
        return
    k = clamp(1.0 - 0.05 * max(0.0, _f(amount)), 0.5, 1.0)
    for e in rec["ev"]:
        if e.get("by") != giver_id and not e.get("open"):
            e["s"] = round(_f(e["s"]) * k, 4)
    _trim(rec)
