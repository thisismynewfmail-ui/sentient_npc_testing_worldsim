"""Social life: conversations, gossip, dialogue with the player, romance and family.

Content rules: romance, intimacy and reproduction only ever involve adults
(18+), require that *both* people are willing (each one's own attraction or
love outweighs their own self-control, they are conscious and not heavily
intoxicated, unrelated, in a private place with nobody watching), and are
presented non-explicitly (a fade-out and a short summary).
"""
import random

from ..core.rng import clamp
from ..items import items as I
from .llm import extract_json
from . import display_mind as DM          # a person held in an NPC Display Stand's field answers from it (sim/display.py)
from . import trauma as TR                # ... and someone who was held in one carries it (ai/trauma.py)
from . import rating as RATING            # the 18+ helpers (mature language for the stand's people only)

TOPICS = ["greeting", "weather", "work", "gossip", "compliment", "complaint", "joke", "news", "flirt", "philosophy", "faith",
          "insult", "family", "hobby", "money"]

LINES = {
    "greeting": ["Good {tod}, {name}!", "Well, if it isn't {name}.", "Hello there, {name}.", "{name}! How are you keeping?"],
    "weather": ["Some weather we're having, eh?", "Looks like {weather} again.", "My knees say there's a storm coming.",
                "Lovely day for it."],
    "work": ["Work's been endless at the {job_place}.", "Business is {biz} these days.", "I've been run off my feet.",
             "Another day, another coin."],
    "gossip": ["Did you hear about {third}? {gossip}", "Between you and me, {third} has been acting strange.",
               "They say {third} {gossip_short}."],
    "compliment": ["You look well today.", "I like your {garment}.", "You always know how to cheer me up.",
                   "Your work at the {job_place} is really something."],
    "complaint": ["I'm in a foul mood, don't mind me.", "Prices keep going up and up.", "I haven't slept properly in days."],
    "joke": ["What do you call a blacksmith who won't stop talking? A forge-et-me-not.", "I'd tell you a joke about the mill, but it's a bit of a grind.",
             "Why did the baker go broke? He kneaded the dough."],
    "news": ["They're building a new {project} by the square.", "The {town} council is up to something again.",
             "I heard {event}."],
    "flirt": ["Has anyone told you that you have lovely {feature}?", "Maybe we could share a drink at the tavern sometime.",
              "I always hope I'll run into you."],
    "philosophy": ["Do you ever wonder what's beyond the mountains?", "Strange how the world keeps turning, whatever we do.",
                   "I read that our great-grandparents had no idea what a {invention} was."],
    "faith": ["I'll be at the temple tonight. You should come.", "The gods watch over us all.", "Prayer does wonders for the soul."],
    "insult": ["You've got some nerve showing your face here.", "Nobody asked for your opinion.", "Get out of my way."],
    "family": ["My {kin} is driving me up the wall.", "The little ones grow so fast.", "Family is everything, isn't it?"],
    "hobby": ["I've been getting into {hobby} lately.", "Nothing beats a bit of {hobby} after work."],
    "money": ["Coin's tight this month.", "I've been putting a little aside each week.", "Have you seen what the {company} shares are doing?"],
}
REACT = {
    "compliment": ("Oh, thank you!", "That's kind of you to say."),
    "joke": ("Ha! That's a good one.", "...that was terrible."),
    "insult": ("How dare you!", "Watch your mouth."),
    "flirt": ("Oh! Well... maybe.", "I'm flattered, but no."),
    "gossip": ("No! Really?", "I shouldn't listen to this."),
}


def choose_topic(rng, a, b, ctx):
    ra = a.mind.rel_of(b.id)
    t = {k: 0.1 for k in TOPICS}
    t["greeting"] = 2.0 if ra["n"] == 0 or ctx.now() - ra.get("last", 0) > 600 else 0.0
    t["weather"] += 0.4
    t["work"] += 0.5 if a.profession else 0.1
    t["gossip"] += a.tags.get("outgoing", 0) * 0.6 + (0.4 if "gossip" in a.d.get("interests", {}) else 0)
    t["compliment"] += max(0.0, ra["like"]) * 0.6 + a.tags.get("kind", 0) * 0.4
    v, _ = a.mind.mood()
    t["complaint"] += max(0.0, 0.45 - v) * 1.5
    t["joke"] += a.tags.get("funny", 0) * 0.8
    t["news"] += 0.4
    t["philosophy"] += a.tags.get("intellectual", 0) * 0.6
    t["faith"] += a.tags.get("pious", 0) * 0.6
    t["insult"] += max(0.0, -ra["like"]) * 1.2 + a.tags.get("rude", 0) * 0.3 + a.mind.emotions.get("anger", 0) * 0.6
    t["family"] += 0.3 if a.d.get("family", {}).get("children") else 0.05
    t["hobby"] += 0.35
    t["money"] += a.tags.get("greedy", 0) * 0.4 + (0.3 if a.d.get("culture") in ("meridian", "iron") else 0)
    if a.adult() and b.adult():
        att = ctx.attraction(a, b)
        t["flirt"] += max(0.0, att - 0.45) * 2.0 * (0.5 + a.tags.get("flirtatious", 0) + a.tags.get("romantic", 0) * 0.5)
        if ctx.taken(a) and ra["romance"] < 0.5:
            t["flirt"] *= 0.15 * (1 - a.values.get("loyalty", 0.5))
    else:
        t["flirt"] = 0.0
    keys = list(t)
    tot = sum(t[k] for k in keys)
    x = rng.random() * tot
    for k in keys:
        x -= t[k]
        if x <= 0:
            return k
    return "weather"


def render_line(rng, topic, a, b, ctx):
    line = rng.choice(LINES[topic])
    third, gossip = ctx.gossip_about(a, b)
    gar = None
    for slot in ("outer_top", "jacket", "hat", "feet_outer"):
        if b.outfit.get(slot):
            gar = b.outfit[slot]["name"].lower()
            break
    feat = rng.choice(["eyes", "hair", "smile", "laugh"])
    repl = {"{name}": b.d["first"], "{tod}": ctx.tod_word(), "{weather}": ctx.weather_word(a), "{job_place}": ctx.job_place(a),
            "{biz}": rng.choice(["slow", "brisk", "steady", "terrible"]), "{third}": third or "the miller",
            "{gossip}": gossip or "They've been seen at the tavern every night.", "{gossip_short}": (gossip or "is in debt").rstrip(".").lower(),
            "{garment}": gar or "outfit", "{project}": ctx.project_word(a), "{town}": ctx.town_name(a), "{event}": ctx.news_word(a),
            "{feature}": feat, "{invention}": rng.choice(["windmill", "printing press", "steam boiler", "telegraph"]),
            "{kin}": rng.choice(["brother", "sister", "mother", "father", "cousin"]), "{hobby}": rng.choice(list(a.d.get("interests", {"gardening": 1})) or ["gardening"]),
            "{company}": ctx.company_word()}
    for k, v in repl.items():
        line = line.replace(k, str(v))
    return line


def apply_topic(rng, topic, a, b, ctx):
    """Relationship and emotion effects of a conversational move from a to b.  Returns b's reaction line."""
    rb = b.mind.rel_of(a.id)
    ra = a.mind.rel_of(b.id)
    now = ctx.now()
    for r in (ra, rb):
        r["familiarity"] = clamp(r["familiarity"] + 0.03)
        r["last"] = now
    react = None
    if topic == "compliment":
        b.mind.adjust(a.id, like=0.06, trust=0.02)
        b.mind.feel("joy", 0.1, a.id, "%s complimented me" % a.d["first"], None, now)
        react = REACT["compliment"][0]
    elif topic == "joke":
        if b.tags.get("funny", 0) + b.tags.get("outgoing", 0) > 0.5:
            b.mind.adjust(a.id, like=0.05)
            b.mind.feel("joy", 0.12, a.id, "a good laugh", None, now)
            react = REACT["joke"][0]
        else:
            b.mind.adjust(a.id, like=-0.01)
            react = REACT["joke"][1]
    elif topic == "insult":
        b.mind.adjust(a.id, like=-0.15, trust=-0.1)
        b.mind.feel("anger", 0.25 * (0.5 + b.tags.get("proud", 0)), a.id, "%s insulted me" % a.d["first"], None, now)
        b.mind.feel("sadness", 0.1 * b.tags.get("anxious", 0.3), a.id, "%s was cruel" % a.d["first"], None, now)
        b.mind.remember(now, "insult", "%s insulted me" % a.name, a.id, None, -0.6, 0.5)
        react = REACT["insult"][0 if b.tags.get("aggressive", 0) > 0.4 else 1]
    elif topic == "flirt":
        att = ctx.attraction(b, a)
        if att > 0.45 and not (ctx.taken(b) and rb["romance"] < 0.4 and b.values.get("loyalty", 0.5) > 0.4):
            b.mind.adjust(a.id, romance=0.06 + att * 0.05, attraction=0.04, like=0.04)
            b.mind.feel("attraction", 0.15 + att * 0.2, a.id, "%s flirted with me" % a.d["first"], None, now)
            b.mind.feel("embarrassment", 0.05, a.id, "I'm blushing", None, now)
            a.mind.adjust(b.id, romance=0.04)
            react = REACT["flirt"][0]
        else:
            b.mind.adjust(a.id, like=-0.03)
            b.mind.feel("discomfort", 0.12, a.id, "%s flirted with me and I'm not interested" % a.d["first"], None, now)
            a.mind.feel("embarrassment", 0.15, b.id, "%s turned me down" % b.d["first"], None, now)
            react = REACT["flirt"][1]
    elif topic == "gossip":
        b.mind.adjust(a.id, familiarity=0.04, trust=0.02 if b.tags.get("outgoing", 0) > 0.4 else -0.02)
        react = REACT["gossip"][0 if b.tags.get("outgoing", 0) > 0.3 else 1]
    else:
        b.mind.adjust(a.id, like=0.015 + 0.02 * a.stats.get("charisma", 0.5))
    a.mind.needs["social"] = clamp(a.mind.needs["social"] + 0.06)
    b.mind.needs["social"] = clamp(b.mind.needs["social"] + 0.05)
    return react


# ---------------------------------------------------------------------------
def willingness(a, b, ctx):
    """How willing adult a is to be intimate with b right now (each person decides for themselves)."""
    if not (a.adult() and b.adult()):
        return 0.0
    if not a.alive or not b.alive or a.body.unconscious or b.body.unconscious:
        return 0.0
    if a.body.bac > 0.15 or b.body.bac > 0.15:
        return 0.0  # too intoxicated to consent
    if ctx.related(a, b):
        return 0.0
    r = a.mind.rel_of(b.id)
    att = max(r["attraction"], ctx.attraction(a, b))
    love = r["romance"]
    # the user's rule: even without love, attraction above one's own self-control is enough - for both people independently
    impulse = att - a.stats.get("self_control", 0.5)
    w = max(love * 1.1 - 0.15, impulse + 0.35)
    if r["like"] < 0:
        w -= 0.5
    if ctx.taken(a) and love < 0.5:
        w -= a.values.get("loyalty", 0.5) * 0.5
    w -= a.mind.emotions.get("fear", 0) + a.mind.emotions.get("disgust", 0) + a.mind.emotions.get("grief", 0)
    return clamp(w)


def can_be_intimate(a, b, ctx):
    if ctx.privacy_of(a) not in ("private", "home"):
        return False
    if ctx.observers(a, exclude=(b.id,)) > 0:
        return False
    return willingness(a, b, ctx) > 0.55 and willingness(b, a, ctx) > 0.55


def conception_chance(a, b):
    """Chance that an intimate moment leads to pregnancy."""
    f, m = (a, b) if a.sex == "f" else (b, a)
    if f.sex != "f" or m.sex != "m":
        return 0.0
    if f.body.pregnant or f.age < 18 or f.age > 46 or m.age < 18:
        return 0.0
    fert = f.phen.get("health", {}).get("fertility", 0.5) * 0.6 + m.phen.get("health", {}).get("fertility", 0.5) * 0.4
    age_f = 1.0 if f.age < 35 else max(0.1, 1.0 - (f.age - 35) * 0.08)
    return clamp(0.12 + fert * 0.18) * age_f


# ---------------------------------------------------------------------------
def persona_prompt(npc, ctx, other_name="the traveller", other_id=None):
    t = sorted(npc.tags.items(), key=lambda kv: -kv[1])
    traits = ", ".join(k.replace("profession:", "works as ") for k, v in t[:10] if not k.startswith("_"))
    emos = ", ".join("%s (%s)" % (k, "; ".join(npc.mind.explain(k)) or "no clear reason") for k, v in npc.mind.dominant(3))
    rel = npc.mind.rel.get(other_id) if other_id else None
    reltxt = "You have never met them." if not rel else "Your feelings toward them: like %.2f, trust %.2f, romance %.2f, tags %s." % (
        rel["like"], rel["trust"], rel["romance"], ",".join(rel["tags"]) or "none")
    mem = " ".join(m["text"] + "." for m in npc.mind.recall(other_id, n=4)) if other_id else ""
    if other_id and hasattr(npc.mind, "recall_relevant"):
        extra = [m["text"] for m in npc.mind.recall_relevant(getattr(npc, "_chat_query", ""), who=other_id, k=4, now=ctx.now())
                 if m["text"] + "." not in mem]
        if extra:
            mem = (mem + " " + " ".join(x + "." for x in extra)).strip()
    outfit = ", ".join(g["name"] + (" (worn)" if int(g.get("q", 1)) >= 4 else "") for g in npc.outfit.values())
    place = ctx.place_desc(npc)
    seen = ""
    player = getattr(getattr(ctx, "s", None), "player", None)
    if other_id and player is not None and other_id == player.id:
        from .society import outfit_words
        seen = " They are wearing %s." % outfit_words(player.outfit)     # people notice what you wear
    out = ("You are %s, a %d-year-old %s %s living in %s. %s\nPersonality: %s.\nValues: %s.\nCurrently: %s; feeling %s.\n"
            "You are wearing: %s. You know what you look like and what you are wearing.\nYou are talking to %s. %s %s\n"
            "Stay in character, speak naturally in 1-3 short sentences, never mention being an AI or a game. "
            "Do not write actions in asterisks or brackets - choose an action in the react tool instead; whatever you agree to do, "
            "you really do. No explicit content." % (npc.name, int(npc.age), "woman" if npc.sex == "f" else "man", npc.profession or "townsperson",
                                      ctx.town_name(npc), npc.d.get("backstory", ""), traits,
                                      ", ".join("%s %.1f" % kv for kv in sorted(npc.values.items(), key=lambda kv: -kv[1])[:5]),
                                      npc.d.get("activity", "idle") + " at " + place, emos or "calm", outfit or "nothing at all",
                                      other_name, reltxt + seen, ("You remember: " + mem) if mem else ""))
    # the NPC Display Stand (ai/display_mind.py, ai/trauma.py, ai/rating.py): held in a field - what that is like, and
    # (18+, with Strong language on) the mature rule; once held in one - what still haunts them.  Empty for everyone else.
    if npc.d.get("display"):
        out += DM.persona_clause(npc, ctx) + RATING.persona_rule(ctx)
    if npc.d.get("trauma"):
        out += TR.persona(npc, ctx)
    return out


TOOLS = [
    {"type": "function", "function": {"name": "react", "description": "Express how you feel and what you do in response.",
                                      "parameters": {"type": "object", "properties": {
                                          "say": {"type": "string", "description": "What you say out loud (1-3 sentences)."},
                                          "emotion": {"type": "string", "enum": ["joy", "sadness", "anger", "fear", "disgust", "surprise",
                                                                                  "affection", "embarrassment", "curiosity", "trust", "contentment"]},
                                          "intensity": {"type": "number"},
                                          "action": {"type": "string", "enum": ["none", "follow", "stop_following", "wait_here", "leave", "go_home",
                                                                                 "trade", "give_gift", "attack", "flee", "hug", "shake_hands",
                                                                                 "wave", "nod", "laugh", "cry", "dance", "sit_down"]},
                                          "like_change": {"type": "number", "description": "-0.2..0.2 change in how much you like them"}},
                                          "required": ["say"]}}}]


INTENTS = [
    ("greet", ("hello", "hi ", "hey", "good morning", "good evening", "greetings", "howdy")),
    ("name", ("your name", "who are you", "who're you")),
    ("job", ("what do you do", "your job", "work as", "profession", "what's your trade")),
    ("town", ("this town", "this place", "about here", "where am i", "history", "lore")),
    ("rumor", ("rumor", "rumour", "gossip", "news", "heard anything")),
    ("follow", ("follow me", "join me", "come with me", "join my party", "travel with me")),
    ("stay", ("stay here", "wait here", "stop following", "leave the party")),
    ("trade", ("trade", "buy", "sell", "shop", "wares", "how much")),
    ("compliment", ("beautiful", "pretty", "handsome", "nice", "lovely", "cute", "like you")),
    ("flirt", ("date", "drink with me", "dinner", "kiss", "love you", "marry")),
    ("insult", ("stupid", "idiot", "ugly", "hate you", "shut up", "moron")),
    ("feel", ("how are you", "how do you feel", "you ok", "what's wrong", "are you alright")),
    ("wave", ("wave",)),
    ("dance", ("dance",)),
    ("hug", ("hug", "embrace")),
    ("sit", ("sit down", "take a seat", "have a seat")),
    ("home", ("go home", "head home")),
    ("gift", ("give me", "can i have", "spare something", "spare me")),
    ("thanks", ("thank", "thanks", "cheers")),
    ("bye", ("bye", "farewell", "see you", "later")),
]


def classify(text):
    t = " " + text.lower() + " "
    for intent, keys in INTENTS:
        if any(k in t for k in keys):
            return intent
    return "chat"


def template_reply(rng, npc, text, ctx, player):
    if npc.d.get("display"):
        return DM.reply(rng, npc, text, ctx, player)      # held in a Display Stand's field (ai/display_mind.py)
    intent = classify(text)
    rel = npc.mind.rel_of(player)
    like = rel["like"]
    first = npc.d["first"]
    v, _ = npc.mind.mood()
    rude = npc.tags.get("rude", 0) > 0.4 or like < -0.3
    out = {"say": "", "emotion": None, "action": "none", "like": 0.0}
    if intent == "greet":
        fam = rel.get("familiarity", 0.0)
        if fam < 0.1:
            out["say"] = rng.choice(["Hello! Don't think I know you.", "Good %s to you." % ctx.tod_word(), "Oh - hello.", "Hm? Hello, stranger."])
        elif fam < 0.35:
            out["say"] = rng.choice(["Oh, hello again.", "It's you - hello.", "Good %s." % ctx.tod_word()])
        else:
            out["say"] = rng.choice(["Back again? Good to see you.", "Hello, friend!", "Ah, there you are."])
        if rude:
            out["say"] = rng.choice(["What do you want?", "Hmph.", "Oh. It's you."])
    elif intent == "name":
        out["say"] = "I'm %s. %s" % (npc.name, rng.choice(["Pleased to meet you.", "And you are?", "Everyone around here knows me."]))
        out["like"] = 0.02
    elif intent == "job":
        out["say"] = ("I'm a %s. %s" % (npc.profession.replace("_", " "), rng.choice(["Honest work.", "Keeps food on the table.",
                                                                                     "Come by the %s sometime." % ctx.job_place(npc)])))\
            if npc.profession else rng.choice(["I'm between things right now.", "Bit of this, bit of that."])
    elif intent == "town":
        out["say"] = ctx.town_blurb(npc)
    elif intent == "rumor":
        third, gossip = ctx.gossip_about(npc, None)
        out["say"] = ("They say %s... %s" % (third, gossip)) if third else rng.choice(["Quiet lately. Too quiet.", "Nothing worth repeating."])
    elif intent == "follow":
        # people can be talked round: asking again, asking nicely, a persuasive tongue and an adventurous soul
        asks = rel.get("asked_follow", 0) + 1
        rel["asked_follow"] = asks
        tl = text.lower()
        sk = 0.15
        try:
            sk = ctx.s.player.skills.get("speech", 0.15)
        except AttributeError:
            pass
        sway = (asks - 1) * 0.12 + (0.12 if "please" in tl else 0) + sk * 0.5 + npc.tags.get("adventurous", 0) * 0.3 \
            + npc.tags.get("kind", 0) * 0.15 + npc.tags.get("impulsive", 0) * 0.15 - npc.tags.get("cautious", 0) * 0.2
        ok = like > 0.25 or (npc.tags.get("adventurous", 0) > 0.5 and like > 0.0) or rel["romance"] > 0.4 or (like > -0.2 and sway > 0.55)
        if ok and like <= 0.25:
            out["say"] = rng.choice(["...Oh, fine. Just for a while.", "You're persistent, I'll give you that. Lead on.",
                                     "Alright, alright - I'll come along."])
        else:
            out["say"] = rng.choice(["Lead the way!", "Alright, I'm with you.", "Why not - I could use an adventure."]) if ok else \
                rng.choice(["I hardly know you.", "I have responsibilities here.", "Maybe once I know you better."])
        out["action"] = "follow" if ok else "none"
    elif intent in ("wave", "dance", "hug", "sit", "home", "gift"):
        shy = npc.tags.get("shy", 0) > 0.5
        warm = like > 0.15 or rel.get("romance", 0) > 0.3
        if intent == "wave":
            out["say"], out["action"] = rng.choice(["Hello!", "There you go!", "Hi!"]), "wave"
        elif intent == "dance":
            ok = (like > -0.1 and not shy) or npc.tags.get("outgoing", 0) > 0.5
            out["say"] = rng.choice(["Ha! Alright, just for you!", "Why not!"]) if ok else rng.choice(["Here? No thank you.", "I don't dance."])
            out["action"] = "dance" if ok else "none"
        elif intent == "hug":
            ok = warm and not rude
            out["say"] = rng.choice(["Come here, you.", "Alright - a quick one."]) if ok else rng.choice(["I'd rather not.", "We're not that close."])
            out["action"] = "hug" if ok else "none"
            out["like"] = 0.02 if ok else -0.02
        elif intent == "sit":
            out["say"], out["action"] = rng.choice(["Good idea, my feet hurt.", "Alright."]), "sit_down"
        elif intent == "home":
            out["say"], out["action"] = rng.choice(["I suppose I should.", "Yes, it's about time."]), "go_home"
        else:
            ok = like > 0.35 or npc.tags.get("generous", 0) > 0.6
            out["say"] = rng.choice(["Here, take this.", "I can spare a little something."]) if ok else rng.choice(["Get your own!", "I don't think so."])
            out["action"] = "give_gift" if ok else "none"
    elif intent == "stay":
        out["say"] = "Alright, I'll wait here."
        out["action"] = "stop_following"
    elif intent == "trade":
        out["say"] = rng.choice(["Let's see what you've got.", "Have a look.", "Prices are fair, I promise."])
        out["action"] = "trade"
    elif intent == "compliment":
        out["say"] = rng.choice(["Oh, stop it!", "You're sweet.", "Ha! Flattery will get you everywhere."]) if like > -0.2 else "Save it."
        out["emotion"] = "joy"
        out["like"] = 0.05
    elif intent == "flirt":
        att = ctx.attraction_to_player(npc)
        if npc.adult() and (att > 0.5 or rel["romance"] > 0.4) and like > 0.1:
            out["say"] = rng.choice(["I'd like that.", "Are you asking me out? ...Yes.", "Meet me at the tavern this evening."])
            out["emotion"] = "affection"
            out["like"] = 0.05
            npc.mind.adjust(player, romance=0.05)
        else:
            out["say"] = rng.choice(["I don't think so.", "That's... not going to happen.", "We barely know each other."])
            out["emotion"] = "embarrassment"
    elif intent == "insult":
        out["say"] = rng.choice(["Watch your tongue.", "Excuse me?!", "You'll regret saying that."]) if npc.tags.get("aggressive", 0) > 0.4 else \
            rng.choice(["That was uncalled for.", "Why would you say that?"])
        out["emotion"] = "anger"
        out["like"] = -0.12
    elif intent == "feel":
        dom = npc.mind.dominant(1)
        if dom:
            why = npc.mind.explain(dom[0][0])
            out["say"] = "Honestly? I feel %s%s." % ({"joy": "happy", "contentment": "content"}.get(dom[0][0], dom[0][0]),
                                                     (" - " + why[-1]) if why else "")
        else:
            out["say"] = "I'm alright, thanks for asking." if v > 0.45 else "Could be better."
        out["like"] = 0.02
    elif intent == "thanks":
        out["say"] = rng.choice(["Any time.", "Don't mention it.", "Of course."])
    elif intent == "bye":
        out["say"] = rng.choice(["Take care.", "Safe travels.", "See you around."])
    else:
        out["say"] = rng.choice(["Hm. Interesting.", "I'm not sure what you mean.", "Is that so?", "Tell me more.",
                                 "You're an odd one, aren't you?"])
    return out


def llm_reply_payload(npc, text, ctx, player_name, player_id):
    system = persona_prompt(npc, ctx, player_name, player_id)
    hist = npc.d.get("chat_player", [])[-6:]
    msgs = [{"role": "system", "content": system}]
    for h in hist:
        msgs.append({"role": h[0], "content": h[1]})
    msgs.append({"role": "user", "content": text})
    return msgs


STAGE = [  # words inside *...* / (...) / [...] in a reply, and the real thing they become
    (("follows", "follow you", "falls in step", "joins you", "comes with you"), "follow"),
    (("hug", "embrace", "holds you"), "hug"), (("wave",), "wave"), (("nod", "bow"), "nod"), (("shake", "handshake"), "shake_hands"),
    (("laugh", "giggle", "chuckle", "grin", "smile"), "laugh"), (("cry", "sob", "tear"), "cry"), (("dance", "twirl"), "dance"),
    (("sits", "sit down", "takes a seat"), "sit_down"), (("walks away", "leaves", "turns away", "storms off"), "leave"),
    (("hands you", "gives you", "offers you"), "give_gift"), (("punch", "slap", "hit", "attack", "lunges"), "attack"),
    (("runs away", "flees", "backs away"), "flee"), (("sigh",), "sigh"), (("blush",), "blush"),
]


def stage_directions(text):
    """Split '*waves* Hello! (smiles)' into the spoken text and the stage directions it contained."""
    import re as _re
    dirs = _re.findall(r"\*([^*]{1,60})\*|\(([^()]{1,60})\)|\[([^\[\]]{1,60})\]", text or "")
    words = [" ".join(x for x in d if x).lower() for d in dirs]
    spoken = _re.sub(r"\*[^*]{1,60}\*|\([^()]{1,60}\)|\[[^\[\]]{1,60}\]", "", text or "")
    spoken = _re.sub(r"\s{2,}", " ", spoken).strip()
    acts = []
    for w in words:
        for keys, act in STAGE:
            if any(k in w for k in keys):
                acts.append(act)
                break
    return spoken, acts


def parse_llm_reply(res):
    if not res:
        return None
    for c in res.get("tool_calls") or []:
        if c.get("name") == "react":
            a = c.get("args") or {}
            return {"say": str(a.get("say", ""))[:400], "emotion": a.get("emotion"), "action": a.get("action", "none"),
                    "like": max(-0.2, min(0.2, float(a.get("like_change", 0) or 0))), "intensity": float(a.get("intensity", 0.3) or 0.3)}
    text = (res.get("text") or "").strip()
    if not text:
        return None
    j = extract_json(text)
    if j and "say" in j:
        return {"say": str(j["say"])[:400], "emotion": j.get("emotion"), "action": j.get("action", "none"),
                "like": max(-0.2, min(0.2, float(j.get("like_change", 0) or 0)))}
    return {"say": text.split("\n")[0][:400], "emotion": None, "action": "none", "like": 0.0}
