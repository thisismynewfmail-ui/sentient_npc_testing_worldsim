"""What a person held in an NPC Display Stand's field feels, does and says - and how everyone else takes the sight.

The body is the field's (sim/display.py holds it in stasis, turns it, limits the pose to the room and the pose
envelope); the mind goes on, and this module is that mind:

  modes      While held, the brain offers exactly one action, Displayed (ai/actions.py; the candidates short-circuit
             and the Brain.switch guard in ai/brain.py).  Inside it a *mode* is chosen every 5-9 s - and at once on
             events (a blow, the captor coming close or opening the stand's panel, kin first seen, a settings change, a
             conversation starting or ending, coming round) - by personality, feelings and circumstance (mood): they
             struggle, panic, plead, call for help, glare, endure, watch, talk, hide their face from the stares, hang
             limp, weep, reel from the spin, doze at night; out cold they hang limp (the server's 'limp').  Each mode
             has its struggle/sag/eye targets (sg, sa, ey: the browser poses the body from them), its lines and its
             gaze - and the gaze follows people as the field turns them (seeing while turning, ai/situation.py's captor).
  feelings   Once a second (tick): the strain of the cuffs (and the fatigue it builds), the spin (dizziness, which
             habituates), the height, the colour, glare, pulse, veil and hum of the field, being stared at, the captor
             close or at the controls, loneliness and boredom, the stasis noticed - with words for why; the trauma
             exposure (ai/trauma.py); people about (kin, visitors, fellow captives, the captor coming and going), the
             bystanders who stare and walk away (judged and remembered), promises not kept.
  changes    on_cfg_change: every settings change felt once (tighter, eased, spun, raised, recoloured...), with the
             captor blamed when they were seen doing it - and the uncanny when not.
  others     saw_displayed: anyone who sees a held person reacts by who they are (kin, children, the pious, the
             curious, the brave, the shy, the frightened) - a kidnapping they saw (a memory, a report, gossip, a guard
             going for the captor - never for the held person); witness_candidates: a look or looking away, pleading
             with the captor (Intercede), and the curious looking a stand over (Examine); rescue_candidates: the kind,
             the brave, the dutiful and family come to free them (FreeFromField) when the captor isn't by; respond:
             someone a held person calls to answers.
  release    on_release: relief, how they take it (flee, rage, relief, cold contempt, shaken), memories, a report, the
             trauma it leaves; rescuers thanked.
  talk       reply (the template replies of someone held: they answer from the field, refuse what they can't do, take
             words of release as a promise) and persona_clause (what the LLM is told: the restraint, the strain and the
             helplessness - never the shape of the body - and the only actions possible).

Nothing here is ever sexual: the shame a held person feels is about being displayed and stared at, never about the
body (the field's sheath covers anyone underdressed and NPC.modesty_exposure() reads 0 while held); no feeling,
line or reaction treats a held person as anything but a frightened captive; nobody arrests, reports or fights them.

The held person's state the server keeps for the mind:
  n.d["display"]  the saved record (sim/display.py _take): at, by, t, how, from, town, preg0, h, arm, leg, hip, tilt,
                  lim, sheath, peak, spin, last (the server's); fat, fpk, shown, v, flags, seen (the mind's)
  n.disp_rt       the transient state (sim/display.py _rt): w, raw, felt, pf, cfg, cfg_v, ko_until (server);
                  mode, sg, sa, fl, dz, ey (the mind's, sent to the browsers), and the mind's own bookkeeping
"""
import math
import random

from ..core import errors
from ..core.rng import clamp
from ..life.memory import GAME_HOUR, GAME_DAY
from ..sim import display_cfg as DC              # pure: no game imports
from . import actions as A
from . import display_lines as DL
from . import situation as SIT
from . import society as SOCIETY
from . import trauma as TR

# mode -> (label, struggle target, sag target, eyes target, line key, (seconds between lines), gaze policy)
MODES = {
    "struggle": ("struggling against the cuffs", 0.85, 0.05, 1.0, "struggle", (5.0, 9.0), "captor"),
    "panic": ("panicking in the field", 1.0, 0.0, 1.0, "panic", (2.5, 4.5), "dart"),
    "plead": ("pleading from the field", 0.12, 0.05, 1.0, "plead", (3.8, 5.5), "captor_visitor"),
    "call": ("calling for help", 0.25, 0.05, 1.0, "call", (2.4, 4.0), "far"),
    "defiant": ("glaring from the field", 0.05, 0.0, 1.0, "defiant", (8.0, 14.0), "captor"),
    "endure": ("enduring it", 0.08, 0.15, 0.25, "endure", (12.0, 20.0), None),
    "watch": ("watching", 0.0, 0.05, 1.0, "watch", (10.0, 18.0), "salient"),
    "talk": ("talking from the field", 0.05, 0.05, 1.0, "talk", (4.0, 7.0), "visitor"),
    "ashamed": ("hiding their face", 0.1, 0.15, 0.3, "ashamed", (6.0, 10.0), "away"),
    "sag": ("hanging limp in the field", 0.0, 1.0, 0.7, "sag", (18.0, 30.0), None),
    "despair": ("weeping in the field", 0.1, 0.6, 0.4, "despair", (9.0, 15.0), None),
    "dizzy": ("reeling in the field", 0.1, 0.4, 0.5, "dizzy", (6.0, 10.0), None),
    "doze": ("drifting off in the field", 0.0, 0.8, 0.0, "doze", (25.0, 40.0), None),
    "engaged": ("talking from the field", 0.05, 0.05, 1.0, None, None, "player"),
    "limp": ("unconscious in the field", 0.0, 1.0, 0.0, None, None, None),
}
SCORED = ("struggle", "panic", "plead", "call", "defiant", "endure", "watch", "talk", "ashamed", "sag", "despair", "dizzy", "doze")
LINE_GAP = 3.0                 # never more than one line per this many (clock) seconds
WITNESS_CD = GAME_HOUR * 4     # a viewer's first-sight reaction to a held person comes at most this often per victim
SEEN_MAX = 40


# ---------------------------------------------------------------------------------------------- small helpers
def _toward(a, b, step):
    return min(b, a + step) if a < b else max(b, a - step)


def _rt_of(n):
    return getattr(n, "disp_rt", None)


def _held_words(secs):
    h = secs / GAME_HOUR
    return "a little while" if h < 2 else "for hours" if h < 12 else "for a day" if h < 48 else "for days"


def _ago_words(secs):
    h = secs / GAME_HOUR
    return "a little while ago" if h < 2 else "hours ago" if h < 20 else "a day ago" if h < 48 else "days ago"


def _close(r):
    """Family, a partner or a friend."""
    return bool(r.get("kin")) or r.get("romance", 0.0) > 0.4 or r.get("like", 0.0) > 0.35


def rel_word(n, oid, mgr=None):
    """What n calls someone close: 'Mum', 'Dad', 'love' for a partner, else their first name."""
    r = n.mind.rel.get(oid) or {}
    k = r.get("kin")
    if k == "mother":
        return "Mum"
    if k == "father":
        return "Dad"
    if k == "spouse" or r.get("romance", 0.0) > 0.5:
        return "love"
    return mgr.name_of(oid) if mgr is not None else "you"


def _relation(n, o):
    """The relation an LLM persona is told ('your mother', 'your husband', 'your friend')."""
    r = n.mind.rel.get(o.id) or {}
    k = r.get("kin")
    if k in ("mother", "father"):
        return k
    if k == "spouse":
        return "husband" if o.sex == "m" else "wife"
    if k == "child":
        return "son" if o.sex == "m" else "daughter"
    if r.get("romance", 0.0) > 0.5:
        return "partner"
    return "friend"


def _adj(m, who, **kw):
    """A relationship change toward someone (nobody, when who isn't known)."""
    if who:
        m.adjust(who, **kw)


def _can_say(rt, now, gap=LINE_GAP):
    return now - rt.get("line_t", -1e9) >= gap


def _say(mgr, n, rt, line, now, kind=None):
    if not line:
        return
    if kind:
        mgr.shout(n, line, kind)
    else:
        mgr.say(n, line)
    rt["line_t"] = now


def _queue(rt, key, now, fmt=None, within=4.0):
    """A reaction line that must not be lost to the line spacing: said as soon as the spacing allows (within a few
    seconds, or dropped)."""
    rt["queue"] = [key, dict(fmt or {}), now + within]


def _flag(d, key):
    """A once-per-hold flag: True the first time (and set), False after."""
    fl = d.setdefault("flags", [])
    if not isinstance(fl, list):
        fl = d["flags"] = []
    if key in fl:
        return False
    fl.append(key)
    if len(fl) > 60:
        del fl[:len(fl) - 60]
    return True


def _acro(n):
    """Fear of heights: the cautious, the anxious and the faint-hearted (the adventurous much less)."""
    t = n.tags
    return clamp(0.2 + t.get("cautious", 0) * 0.5 + t.get("anxious", 0) * 0.5 + (1.0 - n.stats.get("courage", 0.5)) * 0.3
                 - t.get("adventurous", 0) * 0.4)


def _cfg(rt):
    return (rt or {}).get("cfg") or DC.DEFAULTS


def _stand_pos(d):
    at = d.get("at") or [0, 0, 0]
    return (at[0] + 0.5, at[1] + DC.PLATE_H, at[2] + 0.5)


def _report(where, who=None):
    try:
        errors.report(where, who=who)
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------- going in
def on_enter(mgr, n, by, cfg, caught):
    """The field has just taken them (DisplayStands._take; n.disp_rt is fresh, rt cfg/cfg_v set): surprise and fear,
    the uncanny memory of it, the first words, the situation looking at once, the trauma exposure opening."""
    now = mgr.now()
    rt = _rt_of(n)
    if rt is None:
        rt = n.disp_rt = {}
    d = n.d.get("display") or {}
    t, s, m = n.tags, n.stats, n.mind
    courage = s.get("courage", 0.5)
    rt["ph"] = random.uniform(0.0, math.tau)
    rt["re"] = 0.0
    m.feel("surprise", 0.95, None, "everything went dark, and now I'm hanging in a column of light", None, now)
    m.feel("fear", 0.35 + 0.4 * (1.0 - courage), by, "I can't move - the cuffs hold me fast", None, now)
    m.feel("anxiety", 0.4, None, "what is holding me?", None, now)
    cur = t.get("curious", 0) + t.get("intellectual", 0)
    if cur > 0.05:
        m.feel("curiosity", 0.25 * cur, None, "this light - this device", None, now)
    text = "I was pulled out of the dark and found myself floating in a column of light, my wrists and ankles locked in glowing cuffs"
    if rt.get("stripped"):
        text += " - the collar fell away"
    if d.get("sheath"):
        text += " - and the light closed round me like cloth"
    m.remember(now, "uncanny", text, by, [round(v) for v in n.pos], -0.6, 0.95, tags=["uncanny", "display"])
    if d.get("sheath"):
        _sheathed(mgr, n, d, rt, now, said=False)
    line = DL.pick(mgr, "enter", n)
    _say(mgr, n, rt, line, now, "help" if m.emotions.get("fear", 0.0) > 0.6 else None)
    rt["next_line"] = 4.0
    cap = n.d.get("captive")
    if cap:
        cap["realised"] = False                           # a new captivity: it dawns on them afresh (ai/situation.py)
    SIT.mark(n)
    TR.exposure(n, "display", by, 0.4, 0.0, now)
    d["fpk"] = round(m.emotions.get("fear", 0.0), 3)


def _sheathed(mgr, n, d, rt, now, said=True):
    """They know the field's light has closed round them like cloth (and, once, that it covers them)."""
    if not _flag(d, "sheath"):
        return
    m = n.mind
    m.feel("surprise", 0.3, None, "the light closed round me like cloth", None, now)
    m.feel("contentment", 0.1 * (0.5 + n.values.get("modesty", 0.5)), None, "at least the light covers me", None, now)
    rt["sheath_line"] = now + (0.0 if said else 4.5)


# ---------------------------------------------------------------------------------------------- choosing a mode
def mood(mgr, n, rt, now=None):
    """The mode that fits right now: (mode, scores).  The highest wins; a mode held a while keeps a little edge and a
    mode tried lately counts for less (variety)."""
    now = mgr.now() if now is None else now
    d = n.d.get("display") or {}
    t, v, s = n.tags, n.values, n.stats
    e = n.mind.emotions
    F, Ag, X = e.get("fear", 0.0), e.get("anger", 0.0), e.get("anxiety", 0.0)
    S = max(e.get("sadness", 0.0), e.get("grief", 0.0))
    Sh = max(e.get("shame", 0.0), e.get("embarrassment", 0.0))
    Cu, D = e.get("curiosity", 0.0), e.get("discomfort", 0.0)
    held = max(0.0, now - (d.get("t") or now))
    hours = held / GAME_HOUR
    fat = d.get("fat", 0.0)
    energy = n.body.energy
    st = SIT.state(n)
    b, fr, hope = st.get("b", 0.0), st.get("frantic", 0.0), st.get("hope", 1.0)
    cap = st.get("captor")
    capnear = cap is not None and cap[1] < 12.0
    vis = rt.get("visitor")
    kin = rt.get("kin")
    far = rt.get("far")
    tries = SIT.record(n).get("tries", 0)
    new = held < 60.0
    courage = s.get("courage", 0.5)
    g = t.get
    novel = now - rt.get("novel", -1e9) < 15.0
    night = mgr.is_night()
    ex = rt.get("ex", 0.0)                                # short-term exertion: a struggle or a panic winds them
    sc = {
        "struggle": 0.25 + Ag * 0.6 + courage * 0.3 + g("rebellious", 0) * 0.3 + g("impulsive", 0) * 0.25 + v.get("freedom", 0.5) * 0.2
                    + fr * 0.3 - fat * 0.5 - min(0.5, hours / 6.0) - min(0.4, tries * 0.04) + (0.3 if new else 0.0) - ex * 0.7,
        "panic": F * 0.9 + X * 0.4 + g("anxious", 0) * 0.4 + fr * 0.5 - courage * 0.4 - g("calm", 0) * 0.3 - s.get("self_control", 0.5) * 0.2 - 0.25
                 - ex * 0.5,
        "plead": (0.35 + g("kind", 0) * 0.2 + g("shy", 0) * 0.2 + (1.0 - courage) * 0.3 + F * 0.3 + (0.2 if hope < 0.6 else 0.0)) if capnear
                 else ((0.25 + F * 0.3) if vis else -1.0),
        "call": -1.0 if capnear else (0.2 + F * 0.3 + b * 0.3 + g("outgoing", 0) * 0.2 + (0.35 if far else 0.0) + (0.2 if kin else 0.0)
                                      - g("shy", 0) * 0.2 - (0.3 if hope < 0.3 else 0.0)),
        "defiant": g("proud", 0) * 0.5 + g("rebellious", 0) * 0.4 + g("aggressive", 0) * 0.3 + v.get("honor", 0.5) * 0.3 + courage * 0.3
                   + Ag * 0.4 + s.get("willpower", 0.5) * 0.3 - F * 0.5 - 0.2 + (0.2 if capnear else 0.0),
        "endure": 0.15 + g("disciplined", 0) * 0.4 + g("calm", 0) * 0.4 + s.get("willpower", 0.5) * 0.3 + s.get("self_control", 0.5) * 0.3
                  + g("pious", 0) * 0.2 + D * 0.3 - g("impulsive", 0) * 0.3 + min(0.3, hours / 3.0) + ex * 0.2,
        "watch": g("curious", 0) * 0.5 + g("intellectual", 0) * 0.4 + Cu * 0.4 + 0.1 - F * 0.4 - D * 0.3 + (0.2 if novel else 0.0),
        "talk": (0.3 + g("outgoing", 0) * 0.4 + g("kind", 0) * 0.1 + (0.4 if vis[2] else 0.0) - g("shy", 0) * 0.3)
                if (vis and vis[1] < 5.0) else -1.0,
        # the humiliation of being displayed - hung up and gawped at - driven by the eyes on them, never by the body
        "ashamed": (Sh * 0.9 + v.get("modesty", 0.5) * 0.3 + g("shy", 0) * 0.4 + g("proud", 0) * 0.2 - 0.15)
                   if getattr(n, "watched", 0.0) > 0.25 else -1.0,
        "sag": fat * 0.6 + (1.0 - energy) * 0.4 + (1.0 - hope) * 0.5 - s.get("willpower", 0.5) * 0.3 + min(0.4, hours / 12.0) - 0.4
               + ex * 0.3,
        "despair": (S * 0.8 + (0.35 - hope) * 1.5 + 0.1 - g("cheerful", 0) * 0.2)
                   if (hope < 0.35 and now - rt.get("despair_t", -1e9) > 90.0) else -1.0,
        "dizzy": rt.get("dz", 0.0) * 1.3 - 0.1,
        "doze": (0.4 + (0.35 - energy) * 1.5 + g("calm", 0) * 0.2) if (night and energy < 0.35 and not vis and F < 0.3) else -1.0,
    }
    cur = rt.get("mode")
    did = rt.get("did") or {}
    for k in sc:
        if sc[k] <= -1.0:
            continue
        sc[k] += random.uniform(0.0, 0.15)
        if k == cur:
            sc[k] += 0.15                                 # a mood holds a while
        else:
            age = now - did.get(k, -1e9)
            if age < 40.0:
                sc[k] -= 0.3 * (1.0 - age / 40.0)         # variety: what they just tried counts for less
    return max(sc, key=sc.get), sc


def force_mode(n, mode, secs, now):
    """An event forces a mode for a while (a blow: a flinch into panic or a struggle)."""
    rt = _rt_of(n)
    if rt is None or mode not in MODES:
        return
    rt["mode"] = mode
    rt["mode_t"] = now
    rt["re"] = now + secs


def _apply_mode(mgr, n, act, rt, m, now):
    """The bookkeeping of a new mode: what was left is stamped (variety, despair's spacing), the activity label, its
    first line and thought."""
    old = rt.get("_m")
    if old and old != m:
        did = rt.setdefault("did", {})
        did[old] = now
        if old == "despair":
            rt["despair_t"] = now
    rt["_m"] = m
    rt["mode"] = m
    rt["mode_t"] = now
    label = MODES[m][0]
    if act is not None:
        act.label = label
    n.d["activity"] = label
    if m == "struggle":
        rt["str_t"] = now
        rt["str_tried"] = False
    every = MODES[m][5]
    first = act is not None and getattr(act, "first", False) and act.t < 4.0
    if MODES[m][4] and every:
        if first:
            rt["next_line"] = max(0.5, 4.0 - act.t)      # the first mode line waits: it doesn't step on the entry line
        elif _can_say(rt, now):
            _mode_line(mgr, n, rt, m, now)
            rt["next_line"] = random.uniform(*every) * (0.6 if m in ("panic", "plead") else 1.0)
        else:
            rt["next_line"] = min(rt.get("next_line", 1.0), 1.5)
    thought = DL.MODE_THOUGHT.get(m)
    if thought and random.random() < 0.6:
        n.mind.think(now, thought)


def _mode_line(mgr, n, rt, m, now):
    d = n.d.get("display") or {}
    kind = None
    key = MODES[m][4]
    fmt = {}
    target = None
    if m == "plead":
        style = A.plead_style(n)
        key = "plead_" + (style if style in ("beg", "demand", "bargain", "reason") else "beg")
    elif m == "call":
        kind = "help"
    elif m == "panic":
        rt["pc"] = rt.get("pc", 0) + 1
        if rt["pc"] % 2 == 0 and now - getattr(n, "last_scream", -1e9) >= 25.0:
            kind = "scream"                               # (shout's own cooldown would swallow it: said plainly instead)
    elif m == "talk":
        key = "talk_visitor"
        vis = rt.get("visitor")
        kin = rt.get("kin")
        if vis and kin and kin[0] == vis[0]:
            key = "talk_kin"
            fmt = {"rel": rel_word(n, vis[0], mgr), "name": mgr.name_of(vis[0])}
        target = vis[0] if vis else None
    line = DL.pick(mgr, key, n, **fmt)
    _say(mgr, n, rt, line, now, kind)
    if target and target in mgr.active and d:
        _ask_reply(rt, target, now)


# ---------------------------------------------------------------------------------------------- each tick
def step(mgr, n, act, dt):
    """Each tick inside the Displayed action (ctx.display_step): the mode (re-chosen when due or on an event), the body's
    live dynamics (struggle, sag, eyes, the field's flare), the gaze and the lines."""
    rt = _rt_of(n)
    d = n.d.get("display")
    if rt is None or d is None:
        return
    now = mgr.now()
    if "ph" not in rt:
        rt["ph"] = random.uniform(0.0, math.tau)
    # a mode set from outside (a blow, a conversation's cry or lunge, coming round from 'limp')
    if rt.get("mode") != rt.get("_m") and rt.get("mode") in MODES:
        _apply_mode(mgr, n, act, rt, rt["mode"], now)
    eng = mgr.engaged.get(n.id, 0) > now
    if eng != bool(rt.get("_eng")):
        rt["_eng"] = eng
        rt["re"] = 0.0                                    # the player starting or ending a conversation
    m = rt.get("mode")
    if m not in MODES or m == "limp" or now >= rt.get("re", 0.0):
        new, _ = mood(mgr, n, rt, now)
        if eng and new != "panic":
            new = "engaged"                               # talking with the player (unless panicking)
        rt["re"] = now + random.uniform(5.0, 9.0)
        if new != rt.get("_m"):
            _apply_mode(mgr, n, act, rt, new, now)
        m = new
    if act is not None and act.label != MODES[m][0]:
        act.label = MODES[m][0]
        n.d["activity"] = act.label
    spec = MODES[m]
    # the body's dynamics, for the browsers
    tt = mgr.s.tick_n * 0.05
    ph = rt["ph"]
    burst = 1.0
    if m == "struggle":
        burst = 1.0 if math.sin(tt * 1.7 + ph) > -0.2 else 0.25
    elif m == "panic":
        burst = 0.75 + 0.25 * math.sin(tt * 6.0 + ph)
    sg = rt.get("sg", 0.0)
    target = spec[1] * burst
    sg = _toward(sg, target, (6.0 if target > sg else 2.0) * dt)
    if now - rt.get("flinch_t", -1e9) < 0.4:
        sg = max(sg, 0.9)                                 # a flinch
    rt["sg"] = round(sg, 4)
    rt["sa"] = round(_toward(rt.get("sa", 0.05), min(1.0, spec[2] + d.get("fat", 0.0) * 0.3), 0.5 * dt), 4)
    rt["ey"] = round(_toward(rt.get("ey", 1.0), spec[3], 3.0 * dt), 4)
    slack = _cfg(rt).get("slack", 0.4)
    rt["fl"] = round(max(sg * (1.0 - 0.4 * slack), rt.get("fl", 0.0) - 1.5 * dt), 4)
    n.pose = "display"
    if now >= rt.get("gesture_t", -1e9):
        n.anim = "idle"                                   # (a nod or a laugh agreed in conversation holds a moment)
    # short-term exertion: struggling and thrashing wind them (and it passes once they stop)
    if m == "struggle":
        rt["ex"] = round(min(1.0, rt.get("ex", 0.0) + dt / 25.0), 4)
    elif m == "panic":
        rt["ex"] = round(min(1.0, rt.get("ex", 0.0) + dt / 15.0), 4)
    elif rt.get("ex"):
        rt["ex"] = round(max(0.0, rt["ex"] - dt / 40.0), 4)
    # a struggle that has gone on and got nowhere is a failed try (hope falls with tries: ai/situation.py)
    if m == "struggle" and not rt.get("str_tried") and now - rt.get("str_t", now) > 6.0:
        rt["str_tried"] = True
        cap = SIT.record(n)
        cap["tries"] = round(cap.get("tries", 0) + 0.5, 2)
        t = n.tags
        hot = t.get("aggressive", 0) + t.get("proud", 0) + t.get("rebellious", 0) > 0.6
        n.mind.feel("anger" if hot else "fear", 0.12, d.get("by"), "the cuffs won't give", None, now)
    # the gaze, twice a second
    if now - rt.get("look_t", -1e9) >= 0.5:
        rt["look_t"] = now
        _gaze(mgr, n, d, rt, m, now)
    # someone they called to, answering
    rep = rt.get("reply")
    if rep and now >= rep[1]:
        rt["reply"] = None
        respond(mgr, n, rep[0], now)
    q = rt.get("queue")
    if q:
        if now > q[2]:
            rt["queue"] = None
        elif _can_say(rt, now, 1.5):
            rt["queue"] = None
            _say(mgr, n, rt, DL.pick(mgr, q[0], n, **q[1]), now)
    thank = rt.get("thank")
    if thank and now >= thank[1] and _can_say(rt, now, 1.5):
        rt["thank"] = None
        _say(mgr, n, rt, DL.pick(mgr, "intercede_thanks", n, name=mgr.name_of(thank[0])), now)
    # the mode's lines
    every = spec[5]
    if spec[4] and every and m != "engaged":
        rt["next_line"] = rt.get("next_line", 4.0) - dt
        if rt["next_line"] <= 0.0:
            if _can_say(rt, now):
                _mode_line(mgr, n, rt, m, now)
                rt["next_line"] = random.uniform(*every) * (0.6 if m in ("panic", "plead") else 1.0)
            else:
                rt["next_line"] = 0.5


def _visible(n):
    """The people in view right now (this look's percepts): {id: percept}."""
    return {pc["id"]: pc for pc in (n.percepts or ()) if pc.get("kind") == "person"}


def _gaze(mgr, n, d, rt, m, now):
    """Where they look, by the mode's policy.  Only someone in view right now is looked at: a look at someone the
    field turns them away from is held over the shoulder until the perception's upkeep lets it go, and the next pass
    picks them up again as the field brings them round."""
    pol = MODES[m][6]
    if pol is None:
        n.look = None
        return
    vis = _visible(n)
    by = d.get("by")
    pid = mgr.s.player.id

    def look_at(oid):
        if oid is not None and oid in vis:
            n.look = ("ent", oid)
            return True
        return False
    if pol == "player":
        n.look = ("ent", pid)
    elif pol == "captor":
        look_at(by)
    elif pol == "captor_visitor":
        if not look_at(by):
            look_at((rt.get("visitor") or (None,))[0])
    elif pol == "visitor":
        look_at((rt.get("visitor") or (None,))[0])
    elif pol == "dart":
        if now >= rt.get("dart_t", -1e9):
            rt["dart_t"] = now + random.uniform(0.5, 1.2)
            if vis:
                n.look = ("ent", random.choice(list(vis)))
            else:
                n.look = ("yaw", n.yaw + random.uniform(-1.3, 1.3))
    elif pol == "far":
        far = max(vis.values(), key=lambda pc: pc.get("dist", 0.0)) if vis else None
        if far is not None:
            n.look = ("ent", far["id"])
        else:
            n.look = ("yaw", n.yaw + math.sin(now * 0.9 + rt.get("ph", 0.0)) * 1.2)      # sweeping, searching
    elif pol == "salient":
        nid_ = rt.get("new_id")
        if not (nid_ and now - rt.get("novel", -1e9) < 15.0 and look_at(nid_)):
            if not look_at((rt.get("kin") or (None,))[0]) and not look_at(by):
                if vis:
                    look_at(min(vis.values(), key=lambda pc: pc.get("dist", 99.0))["id"])
                else:
                    sp = _stand_pos(d)                    # the cuffs and the lens below them
                    n.look = ("pos", (sp[0], sp[1], sp[2]))
                    n.look_t = now
    elif pol == "away":
        wb = getattr(n, "watched_by", None) or []
        src = wb[0][0] if wb else None
        p = mgr.entity_pos(src) if src else None
        if p is not None:
            ang = math.atan2(-(p[0] - n.pos[0]), -(p[2] - n.pos[2]))
            rel = (ang - n.yaw + math.pi) % math.tau - math.pi
            n.look = ("yaw", n.yaw - 1.3 if rel > 0 else n.yaw + 1.3)          # turned away from the strongest watcher
        else:
            n.look = None


# ---------------------------------------------------------------------------------------------- each second
def _strain_why(d, cfg):
    """The words for the strain: its biggest part (and never the shape of the body - only the hold and the hurt)."""
    arm, leg, hip, tilt = d.get("arm", 0.0), d.get("leg", 0.0), d.get("hip", 0.0), d.get("tilt", 0.0)
    A_ = 0.20 + arm * 2.40
    L = DC.leg_eff(leg, hip, tilt) * DC.LEG_RAD
    parts = [(0.45 * clamp((A_ - 1.0) / 1.6) ** 1.5, "arm"), (0.35 * clamp((L - 0.18) / 0.32) ** 1.5, "leg"),
             (0.25 * (clamp((hip - 15.0) / 30.0) + 0.8 * clamp(-hip / 20.0)), "hip"), (abs(tilt) / 20.0 * 0.3, "tilt")]
    val, big = max(parts)
    if val < 0.01:
        why = "the cuffs hold me fast and won't let go"
    elif big == "arm":
        why = "my arms are held up over my head and won't come down" if arm > 0.6 else \
            "my arms are pulled out wide and won't come down" if arm > 0.45 else "my arms are held out and won't come down"
    elif big == "leg":
        why = "the cuffs drag at my ankles and won't let go"
    elif big == "hip":
        why = "the cuffs wrench at my ankles and won't let up" if hip > 0 else "the cuffs pull me over backward"
    else:
        why = "I'm tipped over in this light"
    if cfg.get("waist"):
        why += " - and a band of light squeezes my middle"
    return why


def tick(mgr, n, dt, cfg, rt, now):
    """Once a real second while held (dt: real seconds since the last call): the feelings of the field and of the
    people about (design 4.4, 4.5, 4.13-4.15)."""
    d = n.d.get("display")
    if d is None:
        return
    dtc = dt * mgr.s.clock.scale
    by = d.get("by")
    t, v, s = n.tags, n.values, n.stats
    m = n.mind
    e = m.emotions
    courage = s.get("courage", 0.5)
    cfg = cfg or DC.DEFAULTS
    # --- the strain of the cuffs (the server computes it from the values the field really holds them at) ---------
    felt = rt.get("felt", 0.0)
    fat = d.get("fat", 0.0)
    fat = clamp(fat + (felt - 0.15) * dtc / 300.0) if felt > 0.15 else max(0.0, fat - dtc / 600.0)
    d["fat"] = round(fat, 4)
    if n.body.unconscious:
        rt["dz"] = round(_toward(rt.get("dz", 0.0), 0.0, 0.5 * dt), 4)
        n.disp_press = 0.0
        return                                            # out cold: nothing reaches them until they come round
    if felt > 0.02:
        m.approach("discomfort", felt * (0.8 + 0.4 * fat), 0.08, by, _strain_why(d, cfg), None, now)
        if felt > 0.4:
            m.approach("anger", felt * 0.4 * (0.5 + t.get("aggressive", 0) + 0.5 * t.get("proud", 0)), 0.04, by,
                       "they're doing this to me on purpose", None, now)
        if felt > 0.6:
            m.approach("fear", felt * 0.3, 0.05, by, "it hurts and it isn't stopping", None, now)
            m.approach("anxiety", felt * 0.3, 0.05, None, "how long can I take this?", None, now)
        m.needs["comfort"] = clamp(m.needs.get("comfort", 0.5) - felt * 0.1 * dtc / 50.0)
    # --- the spin: dizziness (it habituates over a quarter of an hour of turning) ---------------------------------
    w = abs(rt.get("w", 0.0))
    hab = min(0.6, d.get("spin", 0.0) / 900.0)
    base = clamp((w - 0.15) / 1.2) ** 1.2
    k = clamp(0.6 + t.get("anxious", 0) * 0.5 - t.get("calm", 0) * 0.3 + (0.2 if n.age > 60 else 0.0) - t.get("adventurous", 0) * 0.2,
              0.2, 1.4)
    rt["dz"] = round(_toward(rt.get("dz", 0.0), clamp(base * k * (1.0 - hab)), 0.5 * dt), 4)
    dz = rt["dz"]
    if dz > 0.05:
        m.approach("discomfort", dz * 0.6, 0.1, None, "everything keeps spinning", None, now)
        m.approach("anxiety", dz * 0.4, 0.08, None, "the world won't stop turning", None, now)
    # --- the height ------------------------------------------------------------------------------------------------
    hf = clamp((d.get("h", 0.8) - 0.8) / 1.7) * _acro(n)
    rt["hf"] = round(hf, 4)
    if hf > 0.05:
        m.approach("fear", hf * 0.6, 0.06, None, "I'm so high up - if this thing fails I'll fall", None, now)
    # --- the light: its colour, glare, throb, veil and hum -----------------------------------------------------------
    glow = cfg.get("glow", 0.7)
    band = DC.hue_band(cfg.get("color", "#63e6ff"))
    if band == "red":
        m.approach("anxiety", 0.12 * glow, 0.03, None, "the red light feels like a warning", None, now)
    elif band == "blue" and (t.get("calm", 0) > 0.3 or t.get("pious", 0) > 0.4):
        m.approach("contentment", 0.08 * glow, 0.02, None, "the blue light is almost soothing", None, now)
    elif band == "violet":
        m.approach("curiosity", 0.1 * glow * (0.5 + t.get("curious", 0)), 0.03, None, "the light shimmers violet - what is it?", None, now)
    elif band == "green" and t.get("anxious", 0) > 0.4:
        m.approach("disgust", 0.05, 0.02, None, "a sickly green glow", None, now)
    elif band == "yellow":
        m.approach("anxiety", 0.06 * glow, 0.02, None, "this yellow glare", None, now)
    if glow > 0.85:
        m.approach("discomfort", (glow - 0.85) / 0.15 * 0.15, 0.05, None, "the light is blinding", None, now)
    pulse = cfg.get("pulse", 0.6)
    if pulse > 1.5:
        m.approach("anxiety", (pulse - 1.5) * 0.2, 0.04, None, "the throbbing light pounds in my head", None, now)
    veil = cfg.get("veil", 0.15)
    near = getattr(n, "near_people", 0.0)
    if veil > 0.6 and t.get("anxious", 0) > 0.3:
        m.approach("anxiety", (veil - 0.6) * 0.4, 0.04, None, "I can't see out - anything could be out there", None, now)
    if veil > 0.6 and near < 0.2:
        m.approach("loneliness", (veil - 0.6) * 0.3, 0.02, None, "shut away in the light where nobody can see me", None, now)
    if cfg.get("hum", 0.5) > 0.8:
        m.approach("discomfort", (cfg["hum"] - 0.8) * 0.4, 0.03, None, "that droning never stops", None, now)
    # --- who is about (seeing while turning) ------------------------------------------------------------------------
    _look_about(mgr, n, d, rt, now)
    # --- being on show: stared at, hung up like a thing (never about the body: the light covers them) -------------
    watched = getattr(n, "watched", 0.0)
    if watched > 0.15:
        d["shown"] = round(d.get("shown", 0.0) + dtc, 1)
        wb = getattr(n, "watched_by", None) or []
        src = wb[0][0] if wb else None
        who = mgr._watcher_words(n)
        m.approach("embarrassment", watched * (0.3 + 0.3 * v.get("modesty", 0.5) + 0.4 * t.get("shy", 0) + 0.3 * t.get("proud", 0)), 0.05,
                   src, "%s staring at me hanging here like a thing on show" % who, None, now)
        if t.get("proud", 0) > 0 and watched > 0.3:
            m.approach("anger", 0.2 * t.get("proud", 0) * watched, 0.03, src, "they stare at me like an animal in a cage", None, now)
    # --- the captor close, or at the controls ------------------------------------------------------------------------
    st = SIT.state(n)
    cap = st.get("captor")
    if cap and cap[1] < 4.0:
        m.approach("fear", 0.1 + 0.3 * (1.0 - courage), 0.08, by, "they're coming closer", None, now)
    ds = getattr(mgr.s, "displays", None)
    at = tuple(d.get("at") or ())
    aware = n.d.get("aware") or {}
    if ds is not None and ds.menu_at is not None and tuple(ds.menu_at) == at:
        if not rt.get("ctl_on") and aware.get(by, 0.0) >= 0.4:
            rt["ctl_on"] = True                           # once per opening, seen
            m.feel("anxiety", 0.2 + 0.2 * t.get("anxious", 0), by, "they're doing something to the device", None, now)
            m.feel("fear", 0.1 * (1.0 - courage), by, "they're doing something to the device", None, now)
            rt["re"] = 0.0
            if random.random() < 0.7 and _can_say(rt, now, 1.5):
                rt["ctl_t"] = now
                _say(mgr, n, rt, DL.pick(mgr, "controls", n), now)
    else:
        rt["ctl_on"] = False
    # --- alone, and nothing ever happening -----------------------------------------------------------------------------
    rt["alone_t"] = rt.get("alone_t", 0.0) + dtc if near < 0.2 else 0.0
    if rt["alone_t"] > 600.0:
        m.approach("loneliness", 0.25, 0.01, None, "no one comes. no one at all.", None, now)
    if rt["alone_t"] > GAME_DAY and _flag(d, "alone_day"):
        m.remember(now, "captive", "I was left hanging in the light for a long time, alone", by, [round(x) for x in n.pos], -0.6, 0.7,
                   tags=["captive", "display"])
    held = max(0.0, now - (d.get("t") or now))
    if held > 1800.0 and now - rt.get("novel", -1e9) > 300.0:
        m.approach("boredom", 0.2 * (t.get("calm", 0) + 0.5 * t.get("curious", 0)), 0.01, None, "nothing happens here. nothing ever changes.",
                   None, now)
    # --- self-awareness: the body held still for hours ------------------------------------------------------------------
    if held > 8 * GAME_HOUR and _flag(d, "stasis8h"):
        m.feel("surprise", 0.4, None, "hours without hunger, thirst or sleep", None, now)
        m.feel("fear", 0.1, None, "the light is holding my body still", None, now)
        m.remember(now, "uncanny", "I went hours in the light without hunger, thirst or sleep - it held my body still", None,
                   [round(x) for x in n.pos], -0.5, 0.85, tags=["uncanny", "display", "stasis"])
        m.think(now, "It's holding my body still... like time stopped for me.")
    if rt.get("sheath_line") is not None and now >= rt["sheath_line"] and _can_say(rt, now):
        rt["sheath_line"] = None
        _say(mgr, n, rt, DL.pick(mgr, "sheath", n), now)
    if d.get("sheath") and "sheath" not in (d.get("flags") or ()):
        _sheathed(mgr, n, d, rt, now)                     # (the light closed round them while held)
    # --- how hard it presses on them (ai/situation.py frantic), the lasting harm, the worst fear ------------------------
    F = e.get("fear", 0.0)
    n.disp_press = round(felt * 0.25 + dz * 0.2 + hf * 0.2 + veil * 0.1 * t.get("anxious", 0), 4)
    TR.exposure(n, "display", by, 0.4 + felt * 0.6 + F * 0.4 + e.get("embarrassment", 0.0) * 0.2, dtc, now)
    d["fpk"] = round(max(d.get("fpk", 0.0), F), 3)
    # --- the people about: kin, visitors, fellow captives, the captor coming and going, bystanders judged -------------
    _people(mgr, n, d, rt, now)
    # --- a promise to let them go that wasn't kept --------------------------------------------------------------------
    pt = rt.get("promised_t")
    if pt is not None and now - pt > 120.0:
        rt["promised_t"] = None
        _adj(m, by, trust=-0.1)
        m.feel("anger", 0.2, by, "they promised to let me go, and they lied", None, now)
        if _can_say(rt, now, 1.5):
            _say(mgr, n, rt, DL.pick(mgr, "reply_lied", n), now)
        else:
            _queue(rt, "reply_lied", now)
    # --- back after a long time away: the first face they see -------------------------------------------------------------
    if rt.get("ret") is not None:
        vis = _visible(n)
        if any(pc.get("dist", 99.0) < 15.0 for pc in vis.values()) and _can_say(rt, now, 1.5):
            rt["ret"] = None
            _say(mgr, n, rt, DL.pick(mgr, "return", n), now)
        elif now - rt.get("ret_t", now) > 120.0:
            rt["ret"] = None
            m.think(now, "How long has it been...? Nobody came.")


def _look_about(mgr, n, d, rt, now):
    """Who they are aware of right now (4.4): the nearest visitor (within 10 m), someone close (24 m), anyone further
    off (10-40 m), fellow captives, the captor's distance - and newcomers (novelty)."""
    aware = n.d.get("aware") or {}
    by = d.get("by")
    pid = mgr.s.player.id
    met = rt.setdefault("met", {})
    vis = kin = None
    far = False
    fellows = []
    cap_d = None
    people = {}
    for oid, a in aware.items():
        if a < 0.4:
            continue
        if oid == pid:
            pos = mgr.s.player.pos
            o = None
        else:
            o = mgr.active.get(oid)
            if o is None or not o.alive:
                continue                                  # (animals are not in the people list)
            pos = o.pos
        dd = math.dist(pos, n.pos)
        people[oid] = (dd, o)
        if oid not in met:
            met[oid] = now
            if dd < 24.0:
                rt["novel"] = now
                rt["new_id"] = oid
        if oid == by:
            continue
        if o is not None and o.d.get("display"):
            fellows.append((oid, dd))
            continue
        r = n.mind.rel.get(oid) or {}
        close = _close(r)
        if close and dd < 24.0 and (kin is None or dd < kin[1]):
            kin = (oid, dd)
        if dd < 10.0 and (vis is None or dd < vis[1]):
            vis = (oid, dd, close)
        if 10.0 <= dd <= 40.0:
            far = True
    for oid in [k for k in met if aware.get(k, 0.0) < 0.2]:
        met.pop(oid, None)
    if by:
        kp = mgr.known_pos(n, by, 30.0)                   # where they last saw (or heard) them - the field turns them away
        cap_d = math.dist(kp, n.pos) if kp is not None else None
    rt["visitor"], rt["kin"], rt["far"] = vis, kin, far
    rt["fellows"] = fellows
    rt["cap_d"] = cap_d
    rt["people"] = people


def _people(mgr, n, d, rt, now):
    """The held person's side of the people about (4.15): calling to kin and visitors, a word to a fellow captive, the
    captor coming close and going away - and the bystanders who stood and stared and walked away."""
    seen = d.get("seen")
    if not isinstance(seen, dict):
        seen = d["seen"] = {}
    m = n.mind
    by = d.get("by")
    aware = n.d.get("aware") or {}
    people = rt.get("people") or {}
    said = False
    kin = rt.get("kin")
    if kin and aware.get(kin[0], 0.0) >= 0.6:
        key = "k:" + kin[0]
        if now - seen.get(key, -1e9) > 120.0 and _can_say(rt, now):
            seen[key] = round(now, 1)
            m.feel("hope", 0.3, kin[0], "%s is here" % mgr.name_of(kin[0]), None, now)
            _say(mgr, n, rt, DL.pick(mgr, "kin_seen", n, rel=rel_word(n, kin[0], mgr), name=mgr.name_of(kin[0])), now)
            rt["re"] = 0.0                                # call or talk toward them
            said = True
            if kin[1] < 6.0:
                _ask_reply(rt, kin[0], now)
    if not said:
        for oid, (dd, o) in sorted(people.items(), key=lambda kv: kv[1][0]):
            if oid == by or dd > 15.0 or (o is not None and o.d.get("display")):
                continue
            key = "v:" + oid
            if now - seen.get(key, -1e9) <= 300.0:
                continue
            seen[key] = round(now, 1)                     # once per 300 s per person - and then only 40 % of the time
            if random.random() < 0.4 and _can_say(rt, now):
                _say(mgr, n, rt, DL.pick(mgr, "visitor_seen", n), now)
                said = True
                if dd < 6.0 and o is not None:
                    _ask_reply(rt, oid, now)
            break
    if not said:
        for fid, fd in rt.get("fellows") or ():
            key = "f:" + fid
            if now - seen.get(key, -1e9) > 300.0 and _can_say(rt, now):
                seen[key] = round(now, 1)
                _say(mgr, n, rt, DL.pick(mgr, "fellow_seen", n), now)
                said = True
                break
    cap_d = rt.get("cap_d")
    if cap_d is not None and cap_d < 6.0 and aware.get(by, 0.0) >= 0.4:
        if not rt.get("cap_near"):
            rt["cap_near"] = True
            rt["re"] = 0.0                                # the captor coming within 6 m
            if not said and now - seen.get("cn", -1e9) > 60.0 and _can_say(rt, now):
                seen["cn"] = round(now, 1)
                _say(mgr, n, rt, DL.pick(mgr, "captor_near", n), now)
                said = True
    elif cap_d is not None and cap_d > 15.0:
        if rt.get("cap_near"):
            rt["cap_near"] = False
            if not said and now - seen.get("cl", -1e9) > 60.0 and _can_say(rt, now):
                seen["cl"] = round(now, 1)
                _say(mgr, n, rt, DL.pick(mgr, "captor_leaves", n), now)
                said = True
    if len(seen) > SEEN_MAX:
        for k in sorted(seen, key=lambda k: seen[k])[:len(seen) - SEEN_MAX]:
            seen.pop(k, None)
    # the bystanders: who stood and watched, and whether they did anything
    wt = rt.setdefault("watchers", {})
    for oid, (dd, o) in people.items():
        if o is None or oid == by or dd > 15.0 or o.d.get("display"):
            continue
        w = wt.get(oid)
        if w is None:
            w = wt[oid] = [now, now, False]
        w[1] = now
        if not w[2] and _helping(mgr, o, n, by):
            w[2] = True
    for oid, w in list(wt.items()):
        if now - w[1] <= 60.0:
            continue
        wt.pop(oid, None)
        if w[1] - w[0] > 30.0 and not w[2]:
            _walked_away(mgr, n, d, rt, oid, now)


def _helping(mgr, o, n, by):
    """Is o doing something for the held person right now: going for the captor, freeing them, pleading for them,
    reporting it?"""
    br = mgr.brains.get(o.id)
    cur = br.current if br is not None else None
    if cur is None:
        return False
    kw = getattr(cur, "kw", None) or {}
    if cur.name == "fight":
        return kw.get("target") == by
    if cur.name == "free_field":
        return kw.get("rescue") == n.id
    if cur.name == "intercede":
        return kw.get("held") == n.id
    if cur.name == "report":
        return (kw.get("intent") or {}).get("target") == by
    return False


def _walked_away(mgr, n, d, rt, oid, now):
    """Someone stood and stared for more than half a minute and walked off without a word, a plea or help: it is
    judged, and remembered (once per person per hold) - and the town learns who walked past."""
    o = mgr.active.get(oid)
    if o is not None and o.age < 13:
        return                                            # (nobody expects a child to help)
    m = n.mind
    m.adjust(oid, like=-0.12)
    name = mgr.name_of(oid)
    if _flag(d, "by:" + oid):
        m.remember(now, "captive", "%s saw me hanging there and just walked away" % name, oid, [round(x) for x in n.pos], -0.45, 0.5,
                   tags=["captive", "display", "bystander"])
    if random.random() < 0.4 and _can_say(rt, now):
        _say(mgr, n, rt, DL.pick(mgr, "bystander_left", n), now)


def _ask_reply(rt, vid, now):
    """Someone a held person called to will answer in a moment (respond)."""
    if not rt.get("reply"):
        rt["reply"] = [vid, now + random.uniform(1.2, 2.4)]


def respond(mgr, held, vid, now):
    """A visitor the held person called to within 6 m answers (once per 30 s): the brave and the close promise help
    (and mean it: +duty to free them for ten minutes), the rest say they're sorry, they can't."""
    o = mgr.active.get(vid)
    if o is None or not o.alive or o.d.get("display") or o.sleeping or o.body.unconscious or o.age < 8:
        return
    if math.dist(o.pos, held.pos) > 6.0:
        return
    ans = o.d.setdefault("answered_disp", {})
    if now - ans.get(held.id, -1e9) < 30.0:
        return
    ans[held.id] = round(now, 1)
    if len(ans) > 12:
        for k in sorted(ans, key=ans.get)[:4]:
            ans.pop(k, None)
    r = o.mind.rel.get(held.id) or {}
    close = _close(r)
    brave = (o.stats.get("courage", 0.5) > 0.6 or close or o.tags.get("lawful", 0) > 0.5) and o.mind.emotions.get("fear", 0.0) < 0.7
    if brave:
        mgr.say(o, DL.pick(mgr, "witness_reply_help", o))
        pr = o.d.setdefault("promised", {})
        pr[held.id] = round(now, 1)
        if len(pr) > 8:
            for k in sorted(pr, key=pr.get)[:3]:
                pr.pop(k, None)
        rt = _rt_of(held)
        if rt is not None:
            rt.setdefault("watchers", {}).setdefault(vid, [now, now, False])[2] = True
        held.mind.feel("hope", 0.15, vid, "%s said they'd get help" % mgr.name_of(vid), None, now)
    else:
        mgr.say(o, DL.pick(mgr, "witness_reply_afraid", o))
    o.look = ("ent", held.id)


def interceded(mgr, held, o, now):
    """o pleaded with the captor for the held person, where they could hear it (the Intercede action): liked,
    trusted, thanked and remembered (once per person per hold)."""
    d = held.d.get("display")
    if not d:
        return
    rt = _rt_of(held)
    if rt is not None:
        rt.setdefault("watchers", {}).setdefault(o.id, [now, now, False])[2] = True
    if not _flag(d, "int:" + o.id):
        return
    m = held.mind
    m.adjust(o.id, like=0.25, trust=0.2)
    m.feel("gratitude", 0.3, o.id, "%s is pleading for me" % mgr.name_of(o.id), None, now)
    m.feel("hope", 0.15, o.id, "%s is pleading for me" % mgr.name_of(o.id), None, now)
    m.remember(now, "kindness", "%s begged them to let me go" % mgr.name_of(o.id), o.id, [round(x) for x in held.pos], 0.5, 0.6,
               tags=["display", "kindness"])
    if rt is not None:
        rt["thank"] = [o.id, now + random.uniform(1.5, 3.0)]


# ---------------------------------------------------------------------------------------------- the face
def face(mgr, n, rt):
    """After n.expression = n.mind.expression(): the face the field's state shows (4.9)."""
    if rt is None or n.body.unconscious or rt.get("mode") == "limp":
        return                                            # (the browser closes the eyes from uncon)
    m = rt.get("mode")
    if m == "despair":
        n.expression = ("crying", 1.0)
        return
    felt = rt.get("felt", 0.0)
    dom = n.mind.dominant(1)
    domv = dom[0][1] if dom else 0.0
    if felt > 0.55 and domv < felt * 0.9:
        n.expression = ("pain", round(felt, 2))
        return
    dz = rt.get("dz", 0.0)
    if dz > 0.5:
        n.expression = ("uneasy", round(dz, 2))
        return
    e = n.mind.emotions
    if m == "defiant":
        n.expression = ("angry", round(max(0.5, e.get("anger", 0.0)), 2))
    elif m == "doze":
        n.expression = ("sleepy", 0.6)
    elif m == "watch" and e.get("curiosity", 0.0) > 0.2:
        n.expression = ("curious", round(e["curiosity"], 2))


# ---------------------------------------------------------------------------------------------- touched, hit
def on_touch(mgr, n, ev, rt):
    """A sensation reached them (after NPCManager._feel's own appraisal; its Fight/Flee are refused by the switch guard,
    what was felt stays): a blow is a flinch in the cuffs, a forced panic or struggle and a cry; anything else - which
    the field should never let through - is discomfort."""
    if rt is None:
        return
    now = mgr.now()
    d = n.d.get("display") or {}
    kind = ev.get("kind")
    if n.body.unconscious:
        if kind in ("pain", "impact", "hit"):
            TR.bump(n, "display", d.get("by"), 0.05, now)
        return
    if kind in ("pain", "impact", "hit"):
        rt["flinch_t"] = now
        rt["fl"] = 1.0
        F = n.mind.emotions.get("fear", 0.0)
        force_mode(n, "panic" if F > n.stats.get("courage", 0.5) else "struggle", 5.0, now)
        if random.random() < 0.6 and _can_say(rt, now, 1.5):
            _say(mgr, n, rt, DL.pick(mgr, "flinch", n), now)
        TR.bump(n, "display", d.get("by"), 0.05, now)
    else:
        rt["flinch_t"] = max(rt.get("flinch_t", -1e9), now - 0.2)      # half a flinch
        rt["fl"] = max(rt.get("fl", 0.0), 0.5)
        n.mind.approach("discomfort", 0.3, 0.2, ev.get("source"), "someone touched me while I can't move", None, now)


# ---------------------------------------------------------------------------------------------- settings changed
def on_cfg_change(mgr, n, old, new, by):
    """A settings change on their stand, gathered (a dragged slider is one change, felt once): surprise by how much it
    changed, then the strongest thing that changed gives the feelings, the relationship and the line (4.6)."""
    d = n.d.get("display")
    rt = _rt_of(n)
    if d is None or rt is None or n.body.unconscious:
        return
    now = mgr.now()
    t, v, s = n.tags, n.values, n.stats
    m = n.mind
    old = DC.clean_cfg(old)[0]
    new = DC.clean_cfg(new)[0]
    captor = d.get("by")
    by = by or captor
    aware = n.d.get("aware") or {}
    kp = mgr.known_pos(n, by, 20.0) if by else None
    # they saw who did it - or know they are right there (the field had only just turned them away)
    seen = aware.get(by, 0.0) > 0.3 or (kp is not None and math.dist(kp, n.pos) < 8.0)
    lim = d.get("lim") or DC.NO_LIMIT

    def eff(c):
        x = DC.limited(c, lim)
        for k in ("arm", "leg", "hip", "tilt"):
            if old[k] == new[k]:
                x[k] = d.get(k, c[k])                     # what isn't being changed is where the field holds it now
        return x
    dr = DC.strain(eff(new), rt.get("pf", 1.0))[0] - DC.strain(eff(old), rt.get("pf", 1.0))[0]
    drot = new["rot"] - old["rot"]
    dh = new["height"] - old["height"]
    hd = DC.hue_dist(old["color"], new["color"])
    M = abs(dr) * 2 + abs(drot) / 60.0 + abs(dh) / 1.5 + abs(new["glow"] - old["glow"]) + abs(new["veil"] - old["veil"]) + hd / 360.0 \
        + abs(new["pulse"] - old["pulse"]) / 2.0
    if M <= 1e-6:
        return
    src = by if seen else None
    m.feel("surprise", 0.15 + 0.3 * min(1.0, M), src, "the field changed around me", None, now)
    if not seen:
        hour = int(now // GAME_HOUR)
        if _flag(d, "unseen_change:%d" % hour):
            fl = d.get("flags") or []
            d["flags"] = [f for f in fl if not (isinstance(f, str) and f.startswith("unseen_change:") and f != "unseen_change:%d" % hour)]
            m.remember(now, "uncanny", "the light changed by itself while I hung there", None, [round(x) for x in n.pos], -0.3, 0.5,
                       tags=["uncanny", "display"])
            m.think(now, "The light changed by itself...")
    courage = s.get("courage", 0.5)
    acro = _acro(n)
    lines = []
    if dr > 0.05:
        m.feel("fear", 0.15 + dr * 0.6 * (1.0 - 0.5 * courage), src, "the cuffs pulled harder", None, now)
        m.feel("anger", dr * 0.5 * (0.5 + t.get("aggressive", 0) + t.get("proud", 0)), src, "they made it hurt more", None, now)
        if seen:
            m.adjust(by, like=-0.03 - dr * 0.2, trust=-0.02 - dr * 0.2)
        rt["flinch_t"] = now
        rt["fl"] = 1.0
        lines.append("strain_up")
        if dr > 0.25 and seen:
            m.remember(now, "captive", "%s made the field's cuffs pull harder" % mgr.name_of(by), by, [round(x) for x in n.pos], -0.6, 0.7,
                       tags=["captive", "display", "strain"])
    elif dr < -0.05:
        m.feel("joy", 0.1 + abs(dr) * 0.3, None, "the cuffs eased off", None, now)
        if seen and t.get("kind", 0) > 0.4 and m.rel_of(by)["like"] > -0.6:
            m.feel("gratitude", 0.1 * t.get("kind", 0), by, "they eased the cuffs", None, now)
            m.adjust(by, like=0.01, trust=0.01)
        bitter = t.get("proud", 0) + t.get("rebellious", 0) + t.get("aggressive", 0) > t.get("kind", 0) + t.get("shy", 0)
        lines.append("strain_down_bitter" if bitter else "strain_down_thanks")
    if abs(new["rot"]) >= 20.0 and abs(new["rot"]) > abs(old["rot"]) + 10.0:
        m.feel("anxiety", 0.15, src, "it's spinning me faster", None, now)
        lines.append("spin_up")
    elif abs(new["rot"]) <= 0.05 < abs(old["rot"]):
        m.feel("joy", 0.1, None, "the spinning stopped", None, now)
        lines.append("spin_stop")
    if dh >= 0.3:
        if acro > 0.4:
            m.feel("fear", 0.2, src, "it lifted me higher", None, now)
            lines.append("height_up")
        else:
            m.feel("curiosity", 0.05, None, "it lifted me higher", None, now)
    elif dh <= -0.3 and acro > 0.4:
        m.feel("joy", 0.08, None, "it brought me lower", None, now)
        lines.append("height_down")
    if hd > 40.0:
        if m.emotions.get("fear", 0.0) < 0.5:
            m.feel("curiosity", 0.1 * (t.get("curious", 0) + 0.3), None, "the light changed colour", None, now)
        band = DC.hue_band(new["color"])
        lines.append("color_warm" if band in ("red", "yellow") else "color_cool" if band == "blue" else "color_other")
    if new["glow"] > 0.85 >= old["glow"]:
        lines.append("glow_up")
    modest = t.get("shy", 0) > 0.4 or v.get("modesty", 0.5) > 0.6 or t.get("proud", 0) > 0.5
    if new["veil"] - old["veil"] >= 0.3:
        if t.get("anxious", 0) > 0.3:
            m.feel("anxiety", 0.12, None, "I can't see out any more", None, now)
            lines.append("veil_up_anxious")
        elif modest:
            m.feel("joy", 0.05, None, "at least they can't stare at me now", None, now)
            lines.append("veil_up_relief")
    elif old["veil"] - new["veil"] >= 0.3 and getattr(n, "watched", 0.0) > 0.25 and modest:
        m.feel("embarrassment", 0.12, None, "they can all see me again", None, now)
        lines.append("veil_down")
    if new["pulse"] - old["pulse"] >= 0.5:
        lines.append("pulse_up")
    if new["waist"] and not old["waist"]:
        m.feel("discomfort", 0.1, src, "a band of light closed round my middle", None, now)
        lines.append("waist_on")
    if new["slack"] - old["slack"] >= 0.3:
        lines.append("slack_up")
    if not lines and seen and random.random() < 0.3:
        lines.append("settings_seen")
    if lines:
        if _can_say(rt, now, 1.5):
            _say(mgr, n, rt, DL.pick(mgr, lines[0], n), now)
        else:
            _queue(rt, lines[0], now)
    rt["novel"] = now
    rt["re"] = 0.0                                        # a re-score at once
    tile_v = rt.get("cfg_v")
    if isinstance(tile_v, int):
        d["v"] = tile_v                                   # the version they last reacted to


# ---------------------------------------------------------------------------------------------- let go
def on_release(mgr, n, why, by, held, d):
    """Let go (sim/display.py release: the record is gone, they stand beside the plate, awake; Brain.switch passes).
    why: menu, broken, gone, rescued (by = the rescuer), admin, child; held: clock seconds held; d: the record as it
    was.  Relief, how they take it, memories, a report, the trauma it leaves (4.16)."""
    now = mgr.now()
    t, s, m = n.tags, n.stats, n.mind
    e = m.emotions
    d = d or {}
    captor = d.get("by")
    rescuer = by if why == "rescued" and by and by != captor else None
    courage = s.get("courage", 0.5)
    # 1. relief - and the fear easing
    m.feel("joy", 0.55 if rescuer else 0.4, rescuer, "I'm out of the light", None, now)
    for k, f in (("fear", 0.7), ("anxiety", 0.7), ("discomfort", 0.4)):
        if k in e:
            e[k] *= f
    cap = n.d.get("captive")
    if cap:
        cap["b"] = min(cap.get("b", 0.0), 0.4)          # (as the collar coming off: the belief fades from here)
        cap["frantic"] = 0.0
        cap["tries"] = 0                                  # they're out
    # 6. what it leaves (computed first: being shaken by it depends on how bad it was)
    peak = clamp(d.get("peak", 0.0) if isinstance(d.get("peak"), (int, float)) else 0.0)
    fpk = clamp(d.get("fpk", 0.0) if isinstance(d.get("fpk"), (int, float)) else 0.0)
    sev = clamp(0.25 + min(0.4, held / (GAME_HOUR * 12) * 0.4) + peak * 0.25 + fpk * 0.2)
    try:
        TR.add(n, "display", captor, sev, now, cue="display_stand")
    except Exception:
        _report("the display field: trauma", n.id)
    # 2. how they take it
    F, Ag = e.get("fear", 0.0), e.get("anger", 0.0)
    S = max(e.get("sadness", 0.0), e.get("grief", 0.0))
    sc = {"flee": F * 1.2 + t.get("anxious", 0) * 0.5 + t.get("shy", 0) * 0.3 + (1.0 - courage) * 0.4,
          "rage": Ag * 1.1 + t.get("aggressive", 0) * 0.7 + t.get("proud", 0) * 0.4 + courage * 0.3 - 0.35,
          "relief": 0.35 + t.get("kind", 0) * 0.5 + t.get("cheerful", 0) * 0.3,
          "cold": 0.25 + t.get("proud", 0) * 0.4 + t.get("disciplined", 0) * 0.3 + t.get("calm", 0) * 0.3,
          "shaken": sev * 0.8 + S * 0.6 + t.get("anxious", 0) * 0.3 - s.get("willpower", 0.5) * 0.3}
    for k in sc:
        sc[k] += random.uniform(0.0, 0.2)
    how = max(sc, key=sc.get)
    n.d["display_off"] = {"t": round(now, 1), "how": how, "why": why, "held": round(held, 1), "by": captor}
    if rescuer:
        line = DL.pick(mgr, "rescued_thanks", n, name=mgr.name_of(rescuer))
    else:
        line = DL.pick(mgr, "release_" + how, n)
    mgr.say(n, line)
    # 4. memories (and the rescuer's)
    m.remember(now, "captive", "%s held me in a column of light on a metal stand %s, on show where anyone could see%s%s" % (
        mgr.name_of(captor), _held_words(held), " - the cuffs hurt" if peak > 0.35 else "",
        ", and people stared" if d.get("shown", 0.0) > 30.0 else ""), captor, [round(x) for x in n.pos], -0.85, 0.95, tags=["captive", "display"])
    if rescuer:
        m.remember(now, "escape", "%s got me out of the light" % mgr.name_of(rescuer), rescuer, [round(x) for x in n.pos], 0.6, 0.85,
                   tags=["captive", "escape", "display"])
        m.adjust(rescuer, like=0.4, trust=0.35, familiarity=0.1)
        m.feel("gratitude", 0.6, rescuer, "%s got me out of the light" % mgr.name_of(rescuer), None, now)
        ro = mgr.active.get(rescuer)
        if ro is not None and ro.alive:
            ro.mind.remember(now, "rescue", "I freed %s from a strange glowing device" % n.d.get("first", n.name), n.id,
                             [round(x) for x in ro.pos], 0.6, 0.8, tags=["rescue", "display"])
            ro.mind.feel("pride", 0.4, n.id, "I got %s out of that thing" % n.d.get("first", n.name), None, now)
            ro.mind.adjust(n.id, like=0.1)
    if how == "relief" and captor and not rescuer:
        m.adjust(captor, like=0.03)                       # the release itself buys no liking - but relief, a little
    # 5. a report (the captor is the player)
    rage = how == "rage"
    if n.age >= 10 and captor and captor == mgr.s.player.id:
        w = 0.7 + t.get("lawful", 0) * 0.3 + courage * 0.2 + (0.3 if rage else 0.0)
        m.intents.add("report", min(1.3, w), now, target=captor, data={"crime": "kidnapping", "pos": [round(x) for x in n.pos],
                                                                        "victim": n.id}, ttl=GAME_DAY)
    # 3. what they do now (the ordinary brain takes over afterwards: the 'placed' cue sends them away from the place,
    # fear keeps them off the captor, the report intent takes them to a guard)
    br = mgr.brains.get(n.id)
    if br is None:
        return
    cp = mgr.entity_pos(captor) if captor else None
    cd = math.dist(cp, n.pos) if cp is not None else 1e9
    if why in ("broken", "gone"):
        act = A.Disoriented(dur=random.uniform(4.0, 8.0))          # dazed by the field failing
    elif how == "flee":
        act = A.Flee(threat=captor) if cd < 30.0 else A.Disoriented(dur=random.uniform(3.0, 5.0))
    elif how == "rage":
        if courage > 0.6 and Ag > 0.5 and n.body.health() > 0.5 and cd < 10.0 and n.age >= 14:
            act = A.Fight(target=captor)
        else:
            n.last_emote_t = -1e9
            act = A.Emote(kind="rage", line=None)
    elif how == "shaken":
        n.last_emote_t = -1e9
        act = A.Emote(kind="despair", line=None)                   # down onto their knees
    else:
        act = A.Disoriented(dur=random.uniform(3.0, 6.0))
    if not br.switch(act, mgr):
        br.switch(A.Disoriented(dur=random.uniform(3.0, 5.0)), mgr)


def on_return(mgr, n, gap):
    """Back in the world, in the field, after gap clock seconds away (more than a game hour): lonely, needing people -
    and the first face they see hears it (tick)."""
    d = n.d.get("display")
    rt = _rt_of(n)
    if d is None or rt is None:
        return
    now = mgr.now()
    m = n.mind
    m.approach("loneliness", min(0.5, gap / 1200.0 * 0.3), 0.5, None, "nobody came for so long", None, now)
    m.needs["social"] = clamp(m.needs.get("social", 0.5) - min(0.5, gap / 50.0 * 0.035))
    if gap > GAME_DAY and _flag(d, "alone_day"):
        m.remember(now, "captive", "I was left hanging in the light for a long time, alone", d.get("by"), [round(x) for x in n.pos], -0.6, 0.7,
                   tags=["captive", "display"])
    rt["ret"] = round(gap, 1)
    rt["ret_t"] = now
    rt["re"] = 0.0


# ---------------------------------------------------------------------------------------------- the onlookers
def _witness_cat(n, vid, mgr):
    """How a viewer takes the sight: close / close_child first (family and friends - a young child of theirs cries for
    their parent), then child, pious, curious, brave, shy, afraid."""
    r = n.mind.rel.get(vid) or {}
    if r.get("kin") in ("mother", "father") and n.age < 16:
        return "close_child"
    if _close(r):
        return "close"
    t = n.tags
    if n.age < 13:
        return "child"
    if t.get("pious", 0) > 0.5:
        return "pious"
    if t.get("curious", 0) > 0.5 or t.get("intellectual", 0) > 0.5:
        return "curious"
    if n.stats.get("courage", 0.5) > 0.6 or t.get("lawful", 0) > 0.5:
        return "brave"
    if t.get("shy", 0) > 0.5:
        return "shy"
    return "afraid"


def saw_displayed(mgr, n, pc, by, now):
    """n (not held) sees pc - a person held in a field put there by `by` (NPCManager._perceive, and confront).  Inside
    the cooldown it only notes the sight for the brain (display_seen); a first sight in four game hours is shock, a
    feeling by who they are, a kidnapping witnessed (a memory, maybe a report), gossip, a guard going for the captor -
    never for the held person - and something said."""
    if n.d.get("display") or not pc or pc.get("id") == n.id:
        return
    vid = pc["id"]
    o = mgr.active.get(vid)
    od = o.d.get("display") if o is not None else None
    if not od:
        return
    at = list(od.get("at") or [])
    r = n.mind.rel.get(vid) or {}
    close = _close(r)
    ds = n.d.get("display_seen")
    if not isinstance(ds, dict):
        ds = n.d["display_seen"] = {}
    ds[vid] = [round(now, 1), bool(close), at]
    if len(ds) > 8:
        for k in sorted(ds, key=lambda k: ds[k][0])[:len(ds) - 8]:
            ds.pop(k, None)
    seen = n.d.get("seen_displayed")
    if not isinstance(seen, dict):
        seen = n.d["seen_displayed"] = {}
    if now - seen.get(vid, -1e9) < WITNESS_CD:
        return
    seen[vid] = round(now, 1)
    if len(seen) > 24:
        for k in sorted(seen, key=seen.get)[:len(seen) - 24]:
            seen.pop(k, None)
    m = n.mind
    t = n.tags
    name = pc.get("name") or mgr.name_of(vid)
    cat = _witness_cat(n, vid, mgr)
    rel = rel_word(n, vid, mgr)
    m.feel("surprise", 0.6, by, "%s is hanging in a column of light" % name, None, now)
    courage = n.stats.get("courage", 0.5)
    if cat == "close":
        if courage > 0.45 or t.get("aggressive", 0) > 0.3:
            m.feel("anger", 0.6, by, "they've got %s" % name, None, now)
            _adj(m, by, like=-0.55, trust=-0.5)
        else:
            m.feel("fear", 0.5, by, "they've got %s" % name, None, now)
            _adj(m, by, like=-0.55, trust=-0.5, fear=0.2)
        m.feel("sadness", 0.4, vid, "they've got %s" % name, None, now)
    elif cat == "close_child":
        m.feel("fear", 0.5, by, "they've got my %s" % ("mum" if rel == "Mum" else "dad" if rel == "Dad" else name), None, now)
        m.feel("sadness", 0.5, vid, "they've got my %s" % ("mum" if rel == "Mum" else "dad" if rel == "Dad" else name), None, now)
        m.feel("anxiety", 0.4, vid, "what are they doing to them?", None, now)
        _adj(m, by, like=-0.6, trust=-0.6, fear=0.3)
    elif cat == "brave":
        m.feel("anger", 0.4, by, "someone is holding %s like a trophy" % name, None, now)
        _adj(m, by, like=-0.3, trust=-0.3)
    elif cat == "curious":
        m.feel("curiosity", 0.4, None, "what IS that device?", None, now)
        m.feel("fear", 0.15, by, "%s is hanging in a column of light" % name, None, now)
        _adj(m, by, like=-0.2, trust=-0.2)
    elif cat == "pious":
        m.feel("anger", 0.3, by, "this is unnatural", None, now)
        m.feel("disgust", 0.2, None, "this is unnatural", None, now)
        _adj(m, by, like=-0.3)
    elif cat == "shy":
        m.feel("embarrassment", 0.25, None, "I shouldn't stare", None, now)
        m.feel("fear", 0.2, by, "%s is hanging in a column of light" % name, None, now)
        _adj(m, by, like=-0.2)
    elif cat == "child":
        m.feel("fear", 0.45, None, "a person is floating in the light", None, now)
        m.feel("surprise", 0.3, None, "a person is floating in the light", None, now)
        _adj(m, by, like=-0.2, fear=0.2)
    else:
        m.feel("fear", 0.35, by, "%s is hanging in a column of light" % name, None, now)
        m.feel("anxiety", 0.25, None, "what is that thing?", None, now)
        _adj(m, by, like=-0.25, trust=-0.3, fear=0.2)
    kindly = max(t.get("kind", 0), t.get("empathetic", 0))
    if kindly > 0.05:
        m.feel("sadness", 0.2 * kindly, vid, "poor %s" % name, None, now)
    if by:
        SOCIETY.witnessed(mgr, n, "kidnapping", by, vid, pc.get("pos") or o.pos, now)
    told = n.d.get("display_told")
    if not isinstance(told, dict):
        told = n.d["display_told"] = {}
    if n.age >= 10 and now - told.get(vid, -1e9) > GAME_DAY:
        told[vid] = round(now, 1)
        if len(told) > 16:
            for k in sorted(told, key=told.get)[:4]:
                told.pop(k, None)
        m.remember(now, "scandal", "I saw %s held floating in a column of light in %s" % (name, mgr.place_desc(o)), vid,
                   [round(x) for x in o.pos], -0.5, 0.6, tags=["gossip", "display", "kidnapping"])
    helped = False
    br = mgr.brains.get(n.id)
    if n.profession in ("guard", "soldier") and br is not None and by and by == mgr.s.player.id:
        # a guard goes for the captor - never for the held person: at once if they can see them, else after them (the
        # pursuit a reported crime starts: ai/actions.py Pursue, NPCManager.confront)
        cur = br.current
        if mgr.known_pos(n, by, 12.0) is not None:
            if not (cur is not None and cur.name == "fight" and (cur.kw or {}).get("target") == by):
                br.switch(A.Fight(target=by), mgr)
        else:
            n.mind.intents.add("pursue", 1.0, now, target=by, data={"crime": "kidnapping", "pos": [round(x) for x in o.pos], "by": n.id},
                               ttl=GAME_DAY)
            br.interrupt = br.interrupt or "crime"
        helped = True
    else:
        p_say = 0.6 if n.age >= 13 else 0.5
        if cat == "close":
            p_say = 0.9
        elif cat == "close_child":
            p_say = 1.0
        if n.age >= 4 and random.random() < p_say:
            mgr.say(n, DL.pick(mgr, "witness", n, cat=cat, name=name, rel=rel))
            helped = cat in ("close", "close_child", "brave")       # they spoke up for them
    if helped:
        ort = _rt_of(o)
        if ort is not None:
            ort.setdefault("watchers", {}).setdefault(n.id, [now, now, False])[2] = True


def witness_candidates(ctx, n, add):
    """Brain candidates for someone who saw a held person lately (n.d["display_seen"]: for 120 s after seeing) or came
    across a stand (n.d["device_nudge"], 60 s): a look - or looking away -, pleading with the captor (Intercede), and
    for the curious a closer look at the device (Examine)."""
    try:
        _witness_candidates(ctx, n, add)
    except Exception:
        _report("someone who saw a Display Stand", n.id)


def _witness_candidates(ctx, n, add):
    if n.d.get("display"):
        return
    now = ctx.now()
    F = n.mind.emotions.get("fear", 0.0)
    t = n.tags
    ds = n.d.get("display_seen")
    if isinstance(ds, dict) and ds:
        p = ctx.s.player
        for vid, rec in list(ds.items()):
            try:
                t0, close, at = rec[0], bool(rec[1]), rec[2]
            except (TypeError, IndexError):
                ds.pop(vid, None)
                continue
            if now - t0 > 120.0:
                ds.pop(vid, None)
                continue
            o = ctx.npc(vid)
            if o is None or not o.alive or not o.d.get("display"):
                ds.pop(vid, None)
                continue
            if n.age >= 3 and F < 0.85 and now - (n.d.get("exposed_react") or {}).get(vid, -1e9) > 90.0 and ctx.known_pos(n, vid, 6.0):
                away = n.values.get("modesty", 0.5) > 0.6 or t.get("shy", 0) > 0.5 or n.age < 13
                add(0.55 + 0.3 * close, A.ReactTo, "Oh no - %s..." % ctx.name_of(vid) if close else "What is that?",
                    target=vid, away=away, line=None)
            kindly = max(t.get("kind", 0), t.get("empathetic", 0))
            if (close or kindly > 0.5) and n.age >= 10 and F < 0.7 and at and p.body.alive \
                    and math.dist(p.pos, (at[0] + 0.5, at[1], at[2] + 0.5)) < 16.0 \
                    and now - (n.d.get("interceded") or {}).get(vid, -1e9) > 180.0:
                add(0.8 + 0.5 * close + 0.2 * t.get("kind", 0) - 0.3 * F, A.Intercede, "I have to speak up for %s" % ctx.name_of(vid),
                    held=vid)
    nudge = n.d.get("device_nudge")
    if nudge:
        try:
            cell, t0 = list(nudge[0]), float(nudge[1])
        except (TypeError, ValueError, IndexError):
            n.d.pop("device_nudge", None)
            return
        if now - t0 > 60.0:
            n.d.pop("device_nudge", None)
        else:
            add(0.5 + 0.4 * t.get("curious", 0), A.Examine, "What is that strange plate?", pos=cell)


def rescue_candidates(ctx, n, add):
    """Brain candidates for freeing someone held in a field (only while someone is, and the person's own captivity
    belief is low): the dutiful, the kind, the brave, those who like them, family - and whoever promised to help -
    when the captor isn't standing by (guards go anyway)."""
    try:
        _rescue_candidates(ctx, n, add)
    except Exception:
        _report("someone thinking of freeing a person from a Display Stand", n.id)


def _rescue_candidates(ctx, n, add):
    if n.age < 16 or n.body.health() < 0.4 or n.d.get("display") or n.d.get("collar"):
        return
    now = ctx.now()
    if now - n.d.get("free_gaveup", -1e9) < 90.0:
        return                                            # lost their nerve at the plate a moment ago
    res = ctx.field_rescue_target(n)
    if not res:
        return
    cid, cell, spot = res
    r = n.mind.rel.get(cid) or {}
    guard = n.profession in ("guard", "soldier")
    duty = (0.6 if guard else 0.0) + n.tags.get("kind", 0) * 0.4 + n.stats.get("courage", 0.5) * 0.4 + max(0.0, r.get("like", 0.0)) * 0.5 \
        + (0.4 if r.get("kin") else 0.0) + (0.2 if now - (n.d.get("promised") or {}).get(cid, -1e9) < 600.0 else 0.0)
    p = ctx.s.player
    if not guard and p.body.alive and math.dist(p.pos, (cell[0] + 0.5, cell[1], cell[2] + 0.5)) < 8.0:
        duty -= 0.5                                       # not with the one who did it standing right there
    if TR.level(n, "display") > 0.4:
        duty -= 0.3                                       # they know what that light is like
    if duty > 0.45:
        add(0.9 + duty * 0.6, A.FreeFromField, "%s needs help!" % ctx.name_of(cid), stand=list(cell), rescue=cid, spot=list(spot))


# ---------------------------------------------------------------------------------------------- talking
RELEASE_WORDS = ("let you go", "let you down", "free you", "set you free", "release", "get you out", "get you down")


def reply(rng, npc, text, ctx, player):
    """The template reply of someone held (social.template_reply hands them here): they answer from the field, by intent
    and tone, refuse what they can't do (nothing that moves the body, nothing taken into cuffed hands), never
    reciprocate a flirt, and take words of release as a promise.  The action is always 'none'."""
    d = npc.d.get("display") or {}
    e = npc.mind.emotions
    F, Ag = e.get("fear", 0.0), e.get("anger", 0.0)
    hope = SIT.state(npc).get("hope", 1.0)
    tone = "afraid" if F > max(Ag, 0.3) else "angry" if Ag > 0.3 else "despair" if hope < 0.3 else "calm"
    tl = " " + (text or "").lower() + " "
    out = {"say": "", "emotion": None, "action": "none", "like": 0.0}
    now = ctx.now() if hasattr(ctx, "now") else 0.0
    if npc.body.unconscious:
        out["say"] = "..."                                # out cold in the cuffs
        return out
    if any(w in tl for w in RELEASE_WORDS) and " not " not in tl and "never" not in tl:
        out["say"] = DL.pick(ctx, "reply_hope", npc, rng=rng)
        npc.mind.feel("hope", 0.3, player, "they said they'd let me go", None, now)
        rt = _rt_of(npc)
        if rt is not None:
            rt["promised_t"] = now
        out["emotion"] = None
        return out
    from . import social as SOC
    intent = SOC.classify(text or "")
    if intent == "greet":
        out["say"] = DL.pick(ctx, "greet", npc, rng=rng, cat=tone)
    elif intent == "name":
        out["say"] = DL.pick(ctx, "reply_name", npc, rng=rng)
    elif intent == "job":
        out["say"] = DL.pick(ctx, "reply_job" if npc.profession else "reply_chat", npc, rng=rng)
    elif intent in ("follow", "stay", "wave", "dance", "hug", "sit", "home"):
        out["say"] = DL.pick(ctx, "reply_cant", npc, rng=rng)
    elif intent in ("trade", "gift"):
        out["say"] = DL.pick(ctx, "reply_trade", npc, rng=rng)
    elif intent == "compliment":
        out["say"] = DL.pick(ctx, "reply_compliment", npc, rng=rng)
    elif intent == "flirt":
        out["say"] = DL.pick(ctx, "reply_flirt", npc, rng=rng)
        out["emotion"] = "anger"
        out["like"] = -0.05
    elif intent == "insult":
        out["say"] = DL.pick(ctx, "reply_insult", npc, rng=rng)
        out["emotion"] = "anger"
        out["like"] = -0.05
    elif intent == "feel":
        dom = npc.mind.dominant(1)
        if dom:
            why = npc.mind.explain(dom[0][0])
            out["say"] = "Honestly? I feel %s%s." % ({"joy": "happy", "contentment": "content"}.get(dom[0][0], dom[0][0]),
                                                     (" - " + why[0]) if why else "")
        else:
            out["say"] = DL.pick(ctx, "reply_chat", npc, rng=rng)
    elif intent == "thanks":
        out["say"] = DL.pick(ctx, "reply_thanks", npc, rng=rng)
    elif intent == "bye":
        out["say"] = DL.pick(ctx, "reply_bye", npc, rng=rng)
    else:
        out["say"] = DL.pick(ctx, "reply_chat", npc, rng=rng)
    return out


def persona_clause(npc, ctx):
    """What the LLM persona is told about being held ('' unless held): the captivity, the strain and the helplessness -
    never the shape of the body or how the cuffs hold it - and the only actions possible."""
    d = npc.d.get("display")
    if not d:
        return ""
    rt = _rt_of(npc) or {}
    cfg = _cfg(rt)
    now = ctx.now() if hasattr(ctx, "now") else 0.0
    by = d.get("by")
    arm = d.get("arm", 0.0)
    arms = " - your arms are held up over your head" if arm > 0.6 else (" - your arms are held out from your sides" if arm > 0.25
                                                                       else " - your arms are held down at your sides")
    w = abs(rt.get("w", 0.0))
    turn = "The field spins you fast" if w > 0.6 else "The field turns you slowly round" if w > 0.05 else "The field holds you still"
    name_of = getattr(ctx, "name_of", None)
    captor = name_of(by) if (name_of and by) else "Someone"
    aware = npc.d.get("aware") or {}
    right_here = bool(by) and aware.get(by, 0.0) >= 0.5
    here = " and is right here" if right_here else " and you can't see them now"
    felt = rt.get("felt", 0.0)
    cw = DC.comfort_word(felt)
    strain = {"Relaxed": "only a little strain", "Uncomfortable": "an uncomfortable strain", "Straining": "a hard, aching strain",
              "Painful": "a painful strain", "Agony": "an agonising strain"}.get(cw, "strain")
    extra = ""
    if rt.get("dz", 0.0) > 0.15:
        extra += ", dizziness from the turning"
    if rt.get("hf", 0.0) > 0.1:
        extra += ", fear of the height"
    out = (" Right now you are a captive in an alien device: you float %.1f m above a metal display plate inside a translucent"
           " column of %s light, held fast at the wrists and ankles by glowing energy cuffs%s. %s. %s put you here %s%s."
           " You cannot move a limb, leave or reach anything. The field keeps you from feeling hunger, thirst or tiredness, but"
           " you feel everything else: %s%s." % (d.get("h", 0.8), DC.hue_word(cfg.get("color", "#63e6ff")), arms, turn, captor,
                                                  _ago_words(max(0.0, now - (d.get("t") or now))), here, strain, extra))
    if d.get("sheath"):
        out += " The light covers you like a garment."
    if getattr(npc, "watched", 0.0) > 0.25:
        out += " People are staring at you."
    elif getattr(npc, "near_people", 0.0) < 0.2 and not right_here:
        out += " Nobody else is near."
    kin = rt.get("kin")
    mgr_active = getattr(ctx, "active", None)
    if kin and mgr_active is not None and kin[0] in mgr_active:
        o = mgr_active[kin[0]]
        out += " %s, your %s, is here." % (o.d.get("first", o.name), _relation(npc, o))
    out += (" You know exactly where you are and what is happening to you, and you react to it as yourself. The only"
            " actions you can take are none, cry, nod or laugh. Never anything sexual.")
    if npc.body.unconscious:
        out += " Right now you are out cold and cannot answer: reply only with \"...\"."
    return out
