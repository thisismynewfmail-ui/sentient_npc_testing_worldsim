"""What a person held in an NPC Display Stand's field feels, does and says; how others react to seeing them.

STUB (workstream A1).  The server core (sim/display.py) and the hooks in sim/npcs.py call exactly these functions with
exactly these arguments; this stub does the minimum so the stand runs end to end: the held person hangs still and
calm in the field (or in a mode the server forced: a struggle, a cry, out cold), says the plain line of surprise as
the field takes them, and is dazed when let go.  The full mind (design 4: modes and mood scoring, gaze, the feelings
of the field, reactions to every setting, witnesses, intercession and rescue, the release aftermath, conversation and
the persona clause) replaces this file.

The held person's state the server keeps for the mind:
  n.d["display"]  the saved record (sim/display.py _take: at, by, t, how, from, town, preg0, h, arm, leg, hip, tilt, lim,
                  sheath, fat, spin, peak, fpk, shown, v, last, flags, seen)
  n.disp_rt       the transient state (sim/display.py _rt; rt["raw"], rt["felt"] and rt["pf"] are kept by the server;
                  rt["mode"], rt["sg"], rt["sa"], rt["fl"], rt["dz"], rt["ey"] are the mind's and go to the browsers)
Nothing in the mind ever treats a held person as anything but a frightened captive: never sexual.
"""
import random

from . import actions as A
from . import display_lines as DL

# mode -> (label, struggle, sag, eyes)
MODES = {
    "watch": ("held in the field", 0.0, 0.05, 1.0),
    "struggle": ("struggling against the cuffs", 0.85, 0.05, 1.0),
    "despair": ("weeping in the field", 0.1, 0.6, 0.4),
    "limp": ("unconscious in the field", 0.0, 1.0, 0.0),
}


def _toward(a, b, step):
    return min(b, a + step) if a < b else max(b, a - step)


def on_enter(mgr, n, by, cfg, caught):
    """The field has just taken them (from DisplayStands._take; n.disp_rt is fresh)."""
    now = mgr.now()
    n.mind.feel("surprise", 0.9, None, "everything went dark, and now I'm hanging in a column of light", None, now)
    n.mind.feel("fear", 0.3, by, "I can't move my arms or legs", None, now)
    mgr.say(n, DL.pick(mgr, "enter", n))
    rt = getattr(n, "disp_rt", None)
    if rt is not None:
        rt["line_t"] = now


def tick(mgr, n, dt, cfg, rt, now):
    """Once a real second while held (dt: real seconds since the last call): the feelings of the field."""
    d = n.d.get("display")
    if d is not None:
        d["fpk"] = max(d.get("fpk", 0.0), n.mind.emotions.get("fear", 0.0))


def step(mgr, n, act, dt):
    """Each tick inside the Displayed action (ctx.display_step): the mode and the body's live dynamics."""
    rt = getattr(n, "disp_rt", None)
    if rt is None:
        return
    now = mgr.now()
    m = rt.get("mode")
    if m not in MODES or m == "limp" or now >= rt.get("re", 0.0):
        m = rt["mode"] = "watch"
        rt["re"] = now + random.uniform(5.0, 9.0)
    label, sg, sa, ey = MODES[m]
    rt["sg"] = _toward(rt.get("sg", 0.0), sg, (6.0 if sg > rt.get("sg", 0.0) else 2.0) * dt)
    rt["sa"] = _toward(rt.get("sa", 0.05), sa, 0.5 * dt)
    rt["ey"] = _toward(rt.get("ey", 1.0), ey, 3.0 * dt)
    rt["fl"] = max(rt.get("sg", 0.0) * 0.6, rt.get("fl", 0.0) - 1.5 * dt)
    act.label = label
    n.d["activity"] = label
    if now >= rt.get("gesture_t", -1e9):
        n.anim = "idle"


def face(mgr, n, rt):
    """Each tick after the expression is read from the feelings: the face the field's state shows."""
    if rt.get("mode") == "despair":
        n.expression = ("crying", 1.0)


def on_touch(mgr, n, ev, rt):
    """A sensation reached them (after NPCManager._feel's own appraisal): a hit flinches in the cuffs."""
    if ev.get("kind") in ("pain", "impact", "hit"):
        rt["fl"] = 1.0
        rt["flinch_t"] = mgr.now()


def on_cfg_change(mgr, n, old, new, by):
    """A settings change on their stand, gathered (a dragged slider is one change, felt once)."""
    return None


def on_release(mgr, n, why, by, held, d):
    """Let go (sim/display.py release: the record is gone, they stand beside the plate, awake).  why: menu, broken, gone,
    rescued (by = the rescuer), admin, child; held: clock seconds held; d: the record as it was."""
    now = mgr.now()
    n.mind.feel("joy", 0.4, None, "I'm out of the light", None, now)
    mgr.say(n, DL.pick(mgr, "release", n))
    br = mgr.brains.get(n.id)
    if br is not None:
        dur = random.uniform(4.0, 8.0) if why in ("broken", "gone") else random.uniform(3.0, 5.0)
        br.switch(A.Disoriented(dur=dur), mgr)


def on_return(mgr, n, gap):
    """Back in the world in the field after gap clock seconds away (more than a game hour)."""
    return None


def saw_displayed(mgr, n, pc, by, now):
    """n sees pc (a person percept) held in a field put there by `by` (from NPCManager._perceive, and confront)."""
    return None


def witness_candidates(ctx, n, add):
    """Brain candidates for someone who saw a held person (n.d["display_seen"]) or a stand (n.d["device_nudge"])."""
    return None


def rescue_candidates(ctx, n, add):
    """Brain candidates for freeing a held person (ctx.field_rescue_target)."""
    return None


def reply(rng, npc, text, ctx, player):
    """The template reply of someone held (social.template_reply hands them here)."""
    return {"say": DL.pick(ctx, "greet", npc, rng=rng), "emotion": "fear", "action": "none", "like": 0.0}


def persona_clause(npc, ctx):
    """What the LLM persona is told about being held ('' unless held)."""
    return ""
