"""The shared trauma model: lasting harm from captivity, read by the brain (avoidance), perception (flashbacks), sleep
(nightmares) and the persona.  It is fed ONLY by the NPC Display Stand (sim/display.py: exposure while held, add on
release); the API is general (kind, by, severity) so other forms of captivity could plug in later, but the collar, the
chain on a hook, being locked in and the capsule do not feed it, and their speech and behaviour are their own.

STUB (workstream A1): the names and arguments below are the contract the server core (sim/display.py) and the hooks
call; they do nothing yet.  The model itself (design 4.18, fed by the stand alone) replaces this file:

    n.d["trauma"] = {"ev": [{"k", "by", "s", "t", "cue"}] (<= 8, strongest kept), "fl": {by: t}, "nm": t, "av": t, "tl": t}
"""
from ..life.memory import GAME_HOUR

KINDS = {"display": "the light", "collar": "the collar", "chained": "the chain on the wall", "locked": "being locked in",
         "capsule": "the dark"}
HALF = 72 * GAME_HOUR                     # a trauma halves in about three game days with nothing helping


def add(n, kind, by, sev, now, cue=None):
    """A harm of this kind done by `by`, of severity sev 0..1 (merged with the same kind+by within a game day)."""
    return None


def exposure(n, kind, by, k, dt_clock, now):
    """While it goes on (held in a field): the open event grows by k * dt / 1800."""
    return None


def level(n, kind=None, by=None):
    """The strongest matching severity (0 if none)."""
    return 0.0


def tick(mgr, n, now):
    """Every 5 s for active people with a record (from DisplayStands.step): fading, nightmares, flashbacks."""
    return None


def near_device(mgr, n, now, stand_cell):
    """Every 5 s for someone with a record within 10 m of a Display Stand they can see (from DisplayStands.step)."""
    return None


def candidates(ctx, n, add):
    """Brain candidates: keep away from the one who did it."""
    return None


def persona(n, ctx):
    """What the LLM persona is told ('' below level 0.2)."""
    return ""


def kindness(n, giver_id, amount):
    """Kindness from someone else eases every event they did not cause."""
    return None
