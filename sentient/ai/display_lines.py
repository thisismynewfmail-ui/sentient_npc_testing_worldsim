"""Every line a person held in an NPC Display Stand's field - or someone who sees them - says: (plain, mature) pairs.

STUB (workstream A1): pick() has its contract signature and answers from a handful of plain lines so the server core
runs; the full tables (design 4.8: lines by category and situation, each with a plain and a mature variant chosen
through ai/rating.py) replace this file.  Nothing here is ever sexual.
"""
import random

from . import rating as R

LINES = {
    "enter": [("What- what is this?! I can't move!", "What the hell is this?! I can't move!")],
    "greet": [("Please... get me down from here.", "Please... get me down from this damned thing.")],
    "realise": [("I'm a prisoner... on display like some kind of trophy!", "I'm a prisoner... hung up like some damned trophy!")],
    "release": [("I- I'm out... I'm out of it.", "I'm out... I'm out of that damned thing.")],
    "rescue_hope": [("Yes - get me out!", "Yes - get me the hell out!")],
    "device_wary": [("I don't like the look of that thing.", "I don't like the look of that damn thing.")],
    "device_curious": [("What on earth is that?", None)],
}
FALLBACK = [("...", None)]


def category(n):
    """The person's temper for a line split by category (STUB: always 'afraid')."""
    return "afraid"


def pick(mgr, key, n=None, rng=None, cat=None, **fmt):
    """A line for this situation: the person's category when the key is split by one, the mature variant when the
    player accepted the 18+ notice and Strong language is on (rating.mature), formatted with names."""
    rng = rng or random
    lst = LINES.get(key) or FALLBACK
    if isinstance(lst, dict):
        lst = lst.get(cat or category(n)) or lst.get("afraid") or next(iter(lst.values()))
    line = R.choose(rng, rng.choice(lst), R.mature(mgr))
    if fmt:
        try:
            return line.format(**fmt)
        except (KeyError, IndexError, ValueError):
            return line
    return line
