"""The 18+ rating helpers: is mature content on, which variant of a line to say, what the LLM persona is told.

The game is rated for adults for violence, injury and death, captivity and restraint, and psychological distress -
never for sexual content, in any system.  "Mature" means rougher language and rawer distress: it is on when the
browser that joined acknowledged the 18+ notice (Session.mature_ack, from the join message) AND the gameplay setting
Strong language is on (Settings > Gameplay, default on) - so a player who accepted the notice can still choose the
plain lines.  Used by the NPC Display Stand alone: its own (plain, mature) line pairs (ai/display_lines.py: the held person
and witnesses reacting to a held person) and the held person's persona.  No other NPC system reads it (a later pass
over the rest could plug its own line tables into choose/mature).
"""


def mature(ctx):
    """ctx: the NPC manager (anything with .s) or the session."""
    s = getattr(ctx, "s", ctx)
    if not getattr(s, "mature_ack", False):
        return False                                   # the 18+ notice not acknowledged in the browser that joined
    app = getattr(s, "app", None)
    g = ((getattr(app, "settings", None) or {}).get("gameplay") or {})
    return bool(g.get("strong_language", True))        # Settings > Gameplay > Strong language (default on)


def choose(rng, pair, on):
    """(plain, mature) -> one of them: the mature variant 75 % of the time when on (and when there is one)."""
    if isinstance(pair, str):
        return pair
    plain, rough = pair[0], (pair[1] if len(pair) > 1 else None)
    return rough if (on and rough and rng.random() < 0.75) else plain


def persona_rule(ctx):
    return (" Mature themes are allowed: strong language, raw fear, anger, grief and despair, violence and its aftermath"
            " - but never anything sexual.") if mature(ctx) else ""
