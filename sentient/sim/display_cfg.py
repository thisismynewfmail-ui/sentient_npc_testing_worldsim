"""The NPC Display Stand's settings and the maths it shares with the browser - pure: no game imports.

Imported by sim/display.py (the stand) and ai/display_mind.py (what the person held in it feels), and mirrored line
for line by web/js/display_pose.js (the panel, the pose, Node tests): the settings table SPEC and its cleaning rule
clean_cfg (with the one rounding rule both languages compute bit for bit, round_d), the strain a setting puts on a
body and the comfort word for it, the pose envelope (leg_eff / envelope: the legs are never spread wide while the hips
bend or the body reclines), the person factor, colour helpers and the field's constants.

The stand is a sci-fi stasis/restraint field for unwilling people: its pose limits are a safety rule, not a style.
"""
import math
import re

# ---------------------------------------------------------------------------------------------------- the settings
# key: ("f", lo, hi, default, decimals) | ("b", default) | ("c", default) | ("e", choices, default)
SPEC = {
    "rot":    ("f", -90.0, 90.0, 10.0, 1),        # deg/s; + clockwise seen from above, - counter-clockwise, 0 still
    "face":   ("f", 0.0, 359.9, 180.0, 1),        # compass deg (0 north/-z, 90 east/+x); wraps: v % 360 before the clamp
    "sway":   ("f", 0.0, 45.0, 0.0, 1),           # deg, a slow 8 s back-and-forth when not spinning
    "height": ("f", 0.30, 2.50, 0.80, 2),         # m, plate top to feet (limited by the room overhead)
    "bob":    ("f", 0.0, 1.0, 0.40, 2),           # gentle float, visual only
    "tilt":   ("f", -20.0, 20.0, 0.0, 1),         # deg; + reclines back, - leans forward (the pose envelope)
    "arm":    ("f", 0.0, 1.0, 0.35, 3),           # shoulder abduction 0.20 + arm * 2.40 rad
    "leg":    ("f", 0.0, 1.0, 0.25, 3),           # hip abduction leg_eff * LEG_RAD
    "hip":    ("f", -20.0, 45.0, 10.0, 1),        # the ankle cuffs' forward/back offset, as the hip bend it causes
    "slack":  ("f", 0.0, 1.0, 0.40, 2),           # how far the cuffs let limbs move
    "waist":  ("b", False),                       # an energy band at the waist
    "cuffs":  ("e", ("ring", "band"), "ring"),    # cuff style
    "color":  ("c", "#63e6ff"),                   # energy colour: cuffs, tethers, rings, plate glow
    "field":  ("c", "#63e6ff"),                   # field colour: the column and the sheath
    "glow":   ("f", 0.0, 1.0, 0.70, 2),
    "veil":   ("f", 0.0, 1.0, 0.15, 2),           # how frosted the column is (others see them less, they see out less)
    "pulse":  ("f", 0.0, 2.0, 0.60, 2),           # Hz of the column's gentle swell - never a strobe
    "sparks": ("f", 0.0, 1.0, 0.50, 2),
    "hum":    ("f", 0.0, 1.0, 0.50, 2),
    "scan":   ("b", True),
    "light":  ("f", 0.0, 1.0, 0.60, 2),
}
KEYS = tuple(SPEC)            # SPEC order: the only keys ever looked up in a message
DEFAULTS = {k: v[3] if v[0] == "f" else v[1] if v[0] in ("b", "c") else v[2] for k, v in SPEC.items()}

# built-in presets (code constants, not stored; their names are reserved).  Applied as clean_cfg(preset, base=current)
# with the stand's facing kept.
BUILTIN_PRESETS = {
    "Rest":       {"arm": 0.15, "leg": 0.10, "hip": 15.0, "rot": 0.0, "sway": 10.0, "height": 0.6, "veil": 0.2, "glow": 0.5,
                   "pulse": 0.4, "slack": 0.7},
    "Display":    dict(DEFAULTS),
    "Slow turn":  {"rot": 12.0, "arm": 0.35, "leg": 0.25, "height": 0.9},
    "Stasis pod": {"arm": 0.10, "leg": 0.05, "hip": 5.0, "rot": 0.0, "sway": 0.0, "veil": 0.7, "pulse": 0.2, "glow": 0.45,
                   "height": 0.5, "scan": False},
    "Spin":       {"rot": 60.0, "height": 1.0},
}
BUILTIN_ORDER = ("Rest", "Display", "Slow turn", "Stasis pod", "Spin")

_HEX = re.compile(r"#[0-9a-fA-F]{6}")

# ---------------------------------------------------------------------------------------------------- constants
PLATE_H = 3.0 / 16.0      # plate top above the cell's floor
FIELD_PAD = 0.45          # column top above the head (or the raised hands)
HEAD_MARGIN = 0.15        # headroom kept under a ceiling
CHILD_AGE = 18.0          # the field takes adults only
COOL_S = 60.0             # clock seconds a field recovers after a rescue
MENU_REACH = 10.0         # display_cfg / release / reset / preset load
PLACE_REACH = 16.0        # capsule op display
PRESET_MAX, PRESET_NAME_MAX = 12, 24
CFG_KEYS_MAX = 32         # a settings message with more keys than this is junk
RATES = {"arm": 0.45, "leg": 0.45, "hip": 40.0, "tilt": 30.0, "height": 0.6, "spin_acc": 1.2}   # per real second
ENTER_POSE = {"arm": 0.15, "leg": 0.05, "hip": 5.0, "tilt": 0.0}    # limbs start relaxed and are drawn out
LEG_RAD = 0.50            # hip abduction at leg 1 (the envelope)
HIP_RANGE, TILT_MAX = (-20.0, 45.0), 20.0
PULSE_MAX = 2.0           # Hz; the swell is +/-22 %, never a strobe
KO_S = (12.0, 30.0)       # seconds out cold after a knock-out blow while held
SHEATH_EXPO = 0.25        # clothing exposure above which the field's light covers the body
# body proportions for the room check (fractions of the body height H): shoulder height, arm length, shoulder
# half-width, leg length, hip half-width
BODY = {"sh_y": 0.82, "arm": 0.44, "sh_w": 0.13, "leg": 0.53, "hip_w": 0.06}
NO_LIMIT = {"h": 2.5, "arm": 1.0, "leg": 1.0, "ok": True}


def _clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def round_d(v, d):
    """The one rounding rule Python and JS compute bit for bit (halves round up): floor(v * 10**d + 0.5) / 10**d.
    (Python's round() rounds halves to even and JS Math.round rounds them up: 0.125 would be 0.12 here, 0.13 there.)"""
    return math.floor(v * 10 ** d + 0.5) / 10 ** d


def _num(v):
    """A finite number from a message, else None (booleans are not numbers; a huge integer is not finite)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except (OverflowError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _apply(out, raw):
    """Clean raw (anything) onto out (a clean cfg) in place; returns out.  Only the SPEC keys are looked up, in SPEC
    order - unknown keys are never even looked at (a huge object costs nothing)."""
    if not isinstance(raw, dict):
        return out
    for k in KEYS:
        if k not in raw:
            continue
        v = raw.get(k)
        sp = SPEC[k]
        kind = sp[0]
        if kind == "f":
            f = _num(v)
            if f is None:
                continue
            if k == "face":
                f = f % 360.0
            f = _clamp(f, sp[1], sp[2])
            out[k] = round_d(f, sp[4])
        elif kind == "b":
            if isinstance(v, bool):
                out[k] = v
            elif isinstance(v, (int, float)) and (v == 0 or v == 1):
                out[k] = bool(v)
        elif kind == "c":
            if isinstance(v, str) and _HEX.fullmatch(v):
                out[k] = v.lower()
        elif kind == "e":
            if isinstance(v, str) and v in sp[1]:
                out[k] = v
    return out


def clean_cfg(raw, base=None):
    """(cfg, changed_keys): raw (a partial settings object from a browser, a preset, a saved tile - anything) cleaned
    onto base (cleaned first; DEFAULTS when None).  Rejected values keep the base value; changed_keys lists the keys
    whose value differs from the base, in SPEC order.  Mirrored by display_pose.js cleanCfg."""
    start = _apply(dict(DEFAULTS), base) if base is not None else dict(DEFAULTS)
    out = _apply(dict(start), raw)
    return out, [k for k in KEYS if out[k] != start[k]]


def preset_name(raw):
    """A preset's name: a string of 1..24 printable characters (stripped), or None."""
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not 1 <= len(s) <= PRESET_NAME_MAX or not s.isprintable():
        return None
    return s


# ---------------------------------------------------------------------------------------------------- strain, envelope
def leg_eff(leg, hip, tilt):
    """The leg spread the ankle cuffs really allow (0..1 of LEG_RAD): drawn in as the cuffs pull the thighs forward
    (the hip bend) and as the body reclines - legs never spread wide while the hips bend or the body leans back."""
    leg = _num(leg)
    hip = _num(hip)
    tilt = _num(tilt)
    leg = 0.0 if leg is None else _clamp(leg)
    hip = 0.0 if hip is None else _clamp(hip, HIP_RANGE[0], HIP_RANGE[1])
    tilt = 0.0 if tilt is None else _clamp(tilt, -TILT_MAX, TILT_MAX)
    return leg * (1.0 - 0.5 * _clamp(hip / 45.0)) * (1.0 - 0.4 * _clamp(tilt / 20.0))


def envelope(hip, tilt):
    """The non-sexual pose envelope: (hip bend deg in [-20, 45], tilt deg in [-20, 20], the most hip abduction a leg
    may have in rad = LEG_RAD * leg_eff(1, hip, tilt)).  No setting, preset, junk message or struggle goes past it."""
    h = _num(hip)
    t = _num(tilt)
    h = 0.0 if h is None else _clamp(h, HIP_RANGE[0], HIP_RANGE[1])
    t = 0.0 if t is None else _clamp(t, -TILT_MAX, TILT_MAX)
    return h, t, LEG_RAD * leg_eff(1.0, h, t)


def strain(cfg, pf=1.0):
    """(raw, felt): how hard the cuffs pull on a body held at these values (arm, leg, hip, tilt, slack, waist - on the
    server the field's current, room-limited values; in the panel the targets limited by the room), felt through the
    person factor pf.  Mirrored by display_pose.js strain (which also gives comfort = 1 - felt)."""
    g = cfg.get if isinstance(cfg, dict) else (lambda k, d=None: d)

    def f(k):
        v = _num(g(k, DEFAULTS[k]))
        sp = SPEC[k]
        return DEFAULTS[k] if v is None else _clamp(v, sp[1], sp[2])
    arm, leg, hip, tilt, slack = f("arm"), f("leg"), f("hip"), f("tilt"), f("slack")
    waist = bool(g("waist", False))
    A = 0.20 + arm * 2.40                                  # shoulder abduction, rad (0.20 .. 2.60)
    L = leg_eff(leg, hip, tilt) * LEG_RAD                  # hip abduction, rad (0 .. 0.50)
    sa = _clamp((A - 1.0) / 1.6) ** 1.5                    # arms: nothing below ~57 deg, full at 149 deg
    sl = _clamp((L - 0.18) / 0.32) ** 1.5                  # legs: nothing below ~10 deg, full at 29 deg
    sh = _clamp((hip - 15.0) / 30.0) + 0.8 * _clamp(-hip / 20.0)    # hips: flexed past 15 deg, or arched back
    st = abs(tilt) / 20.0 * 0.3
    raw = _clamp((0.45 * sa + 0.35 * sl + 0.25 * sh + st) * (1.15 - 0.3 * slack) + (0.05 if waist else 0.0))
    p = _num(pf)
    felt = _clamp(raw * (1.0 if p is None else p))
    return raw, felt


def person_factor(age, endurance=0.5, strength=0.5):
    """How hard a given strain is on this body: older, less enduring and weaker people feel it more (0.6 .. 1.8)."""
    age = _num(age) or 30.0
    e = _num(endurance)
    s = _num(strength)
    e = 0.5 if e is None else e
    s = 0.5 if s is None else s
    return _clamp((1.0 + max(0.0, age - 40.0) / 60.0) * (1.2 - 0.4 * e) * (1.1 - 0.2 * s), 0.6, 1.8)


COMFORT_WORDS = ((0.15, "Relaxed"), (0.35, "Uncomfortable"), (0.60, "Straining"), (0.85, "Painful"), (9.0, "Agony"))


def comfort_word(felt):
    for lim, w in COMFORT_WORDS:
        if felt < lim:
            return w
    return "Agony"


def limited(cfg, lim):
    """The targets the field can really reach here: cfg with arm, leg and height limited by the room (lim)."""
    out = dict(cfg)
    lim = lim or NO_LIMIT
    out["arm"] = min(cfg.get("arm", DEFAULTS["arm"]), lim.get("arm", 1.0))
    out["leg"] = min(cfg.get("leg", DEFAULTS["leg"]), lim.get("leg", 1.0))
    out["height"] = max(0.05, min(cfg.get("height", DEFAULTS["height"]), lim.get("h", 2.5)))
    return out


# ---------------------------------------------------------------------------------------------------- colours
def rgb(hexcol):
    """'#rrggbb' -> (r, g, b) in 0..1 (anything else: the default energy colour)."""
    s = hexcol if isinstance(hexcol, str) and _HEX.fullmatch(hexcol) else DEFAULTS["color"]
    return int(s[1:3], 16) / 255.0, int(s[3:5], 16) / 255.0, int(s[5:7], 16) / 255.0


def hsv(hexcol):
    """(hue deg 0..360, saturation 0..1, value 0..1)."""
    r, g, b = rgb(hexcol)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d <= 1e-9:
        h = 0.0
    elif mx == r:
        h = 60.0 * (((g - b) / d) % 6.0)
    elif mx == g:
        h = 60.0 * ((b - r) / d + 2.0)
    else:
        h = 60.0 * ((r - g) / d + 4.0)
    return h % 360.0, (d / mx if mx > 0 else 0.0), mx


def hue_dist(a, b):
    """Degrees round the colour wheel between two colours' hues (0..180)."""
    d = abs(hsv(a)[0] - hsv(b)[0]) % 360.0
    return min(d, 360.0 - d)


def hue_band(hexcol):
    """What a held person makes of the light's colour: 'grey' (washed out), 'red' (red and orange: alarm), 'yellow',
    'green', 'blue' (blue and cyan: calm) or 'violet' (strange, curious)."""
    h, s, v = hsv(hexcol)
    if s < 0.2 or v < 0.08:
        return "grey"
    if h < 40.0 or h >= 330.0:
        return "red"
    if h < 90.0:
        return "yellow"
    if h < 160.0:
        return "green"
    if h < 260.0:
        return "blue"
    return "violet"


_HUE_WORDS = ((15, "red"), (40, "orange"), (70, "amber"), (90, "yellow"), (160, "green"), (195, "cyan"), (260, "blue"),
              (290, "violet"), (330, "magenta"), (361, "red"))


def hue_word(hexcol):
    """The colour's name as a person would say it ('cyan', 'violet', 'pale' for washed-out light)."""
    h, s, v = hsv(hexcol)
    if s < 0.2:
        return "white" if v > 0.7 else "pale"
    for lim, w in _HUE_WORDS:
        if h < lim:
            return w
    return "red"
