"""Persona: the personality tags, values, stats, skills and tastes of a person.

Persona tags are weights 0..1.  They come from inherited temperament (Big
Five and more, see genome.py), the culture and town a person grew up in,
their family's wealth and their profession, plus life experience (tags drift
as memories accumulate).  Everything downstream reads tags: clothing style,
job choice, schedule, likes/dislikes, which actions feel rewarding, what
counts as shameful, who they find attractive, how they fight or flee.
"""
import random

from ..core.rng import clamp

CULTURE_VALUES = {
    "hearth": {"tradition": 0.7, "community": 0.8, "piety": 0.5, "wealth": 0.3, "honor": 0.5, "freedom": 0.4, "modesty": 0.6},
    "iron": {"tradition": 0.4, "community": 0.4, "piety": 0.3, "wealth": 0.8, "honor": 0.4, "freedom": 0.5, "modesty": 0.4},
    "sun": {"tradition": 0.6, "community": 0.6, "piety": 0.6, "wealth": 0.6, "honor": 0.7, "freedom": 0.5, "modesty": 0.7},
    "frost": {"tradition": 0.7, "community": 0.6, "piety": 0.4, "wealth": 0.3, "honor": 0.9, "freedom": 0.6, "modesty": 0.4},
    "verdant": {"tradition": 0.6, "community": 0.7, "piety": 0.7, "wealth": 0.2, "honor": 0.4, "freedom": 0.7, "modesty": 0.3},
    "aurelian": {"tradition": 0.8, "community": 0.5, "piety": 0.6, "wealth": 0.6, "honor": 0.8, "freedom": 0.3, "modesty": 0.6},
    "meridian": {"tradition": 0.2, "community": 0.4, "piety": 0.2, "wealth": 0.8, "honor": 0.3, "freedom": 0.8, "modesty": 0.35},
    "ashen": {"tradition": 0.2, "community": 0.5, "piety": 0.2, "wealth": 0.5, "honor": 0.3, "freedom": 0.9, "modesty": 0.2},
    "stone": {"tradition": 0.8, "community": 0.7, "piety": 0.5, "wealth": 0.6, "honor": 0.7, "freedom": 0.4, "modesty": 0.6},
    "neo": {"tradition": 0.5, "community": 0.75, "piety": 0.4, "wealth": 0.65, "honor": 0.75, "freedom": 0.55, "modesty": 0.6},
    "elder": {"tradition": 0.95, "community": 0.85, "piety": 0.75, "wealth": 0.4, "honor": 0.85, "freedom": 0.3, "modesty": 0.65},
}

INTERESTS = ["music", "books", "gardening", "cooking", "fishing", "hunting", "gossip", "gambling", "drinking", "fashion", "religion",
             "politics", "history", "machines", "animals", "art", "dancing", "sports", "money", "romance", "nature", "crafts",
             "stargazing", "fighting", "travel", "collecting"]

PROF_SKILL = {
    "butcher": "cooking", "baker": "cooking", "blacksmith": "smithing", "carpenter": "crafting", "weaver": "crafting",
    "tailor": "crafting", "tanner": "crafting", "potter": "crafting", "glassblower": "crafting", "brewer": "cooking",
    "alchemist": "alchemy", "jeweler": "crafting", "printer": "crafting", "scribe": "speech", "cheesemaker": "cooking",
    "chandler": "crafting", "beekeeper": "farming", "dyer": "crafting", "miller": "farming", "mason": "building",
    "gunsmith": "smithing", "tinkerer": "crafting", "fishmonger": "trade", "grocer": "trade", "barkeep": "speech", "cook": "cooking",
    "pawnbroker": "trade", "banker": "trade", "stockbroker": "trade", "doctor": "medicine", "priest": "speech", "librarian": "speech",
    "merchant": "trade", "clothier": "trade", "barber": "crafting", "animal_trainer": "animal_handling", "armorer": "smithing",
    "fletcher": "crafting", "farmer": "farming", "lumberjack": "woodcutting", "miner": "mining", "guard": "melee", "noble": "speech",
    "musician": "music", "teacher": "speech", "florist": "farming", "executive": "trade", "builder": "building", "fisher": "fishing",
    "hunter": "bow", "shepherd": "animal_handling", "clerk": "speech", "laborer": "building", "soldier": "melee",
    "barista": "cooking", "explorer": "survival", "noodle_chef": "cooking", "arcade_keeper": "trade", "curator": "speech",
    "cashier": "trade",
}


def derive_tags(rng, temper, culture, wealth_tier, profession=None, age=30, sex="f", traits=()):
    t = temper
    c = CULTURE_VALUES.get(culture, CULTURE_VALUES["hearth"])
    tags = {}

    def add(k, v):
        tags[k] = clamp(tags.get(k, 0.0) + v)
    # temperament-driven
    add("outgoing", (t["extraversion"] - 0.4) * 1.4)
    add("shy", (0.55 - t["extraversion"]) * 1.4)
    add("kind", (t["agreeableness"] - 0.35) * 1.3 + t["empathy"] * 0.3)
    add("rude", (0.45 - t["agreeableness"]) * 1.3)
    add("hardworking", (t["conscientiousness"] - 0.35) * 1.4)
    add("lazy", (0.4 - t["conscientiousness"]) * 1.4)
    add("anxious", (t["neuroticism"] - 0.45) * 1.5)
    add("calm", (0.5 - t["neuroticism"]) * 1.2)
    add("curious", (t["openness"] - 0.35) * 1.4)
    add("intellectual", (t["intellect"] - 0.45) * 1.4 + t["openness"] * 0.2)
    add("creative", (t["creativity"] - 0.45) * 1.5)
    add("musical", (t["musicality"] - 0.5) * 1.8)
    add("impulsive", (t["impulsivity"] - 0.45) * 1.5)
    add("disciplined", (0.5 - t["impulsivity"]) * 1.2 + t["conscientiousness"] * 0.3)
    add("aggressive", (t["aggression"] - 0.5) * 1.6)
    add("gentle", (0.45 - t["aggression"]) * 1.4)
    add("adventurous", (t["risk"] - 0.4) * 1.4)
    add("cautious", (0.5 - t["risk"]) * 1.3)
    add("romantic", (t["romance"] - 0.4) * 1.4)
    add("pious", (t["faith"] - 0.45) * 1.2 + c["piety"] * 0.5 - 0.25)
    add("greedy", (t["greed"] - 0.5) * 1.6 + c["wealth"] * 0.2)
    add("generous", (0.5 - t["greed"]) * 1.2 + t["empathy"] * 0.3)
    add("funny", (t["humor"] - 0.45) * 1.4)
    add("serious", (0.5 - t["humor"]) * 1.0)
    add("empathetic", (t["empathy"] - 0.4) * 1.4)
    add("flirtatious", (t["romance"] - 0.55) * 1.2 + (t["extraversion"] - 0.5) * 0.6)
    # culture & tradition
    add("traditional", c["tradition"] * 0.8 - t["openness"] * 0.3)
    add("modern", (1 - c["tradition"]) * 0.7 + (0.4 if culture == "meridian" else (0.3 if culture == "neo" else 0)))
    add("proud", c["honor"] * 0.6 + (t["extraversion"] - 0.5) * 0.4)
    add("modest", c["modesty"] * 0.8 - t["extraversion"] * 0.2)
    add("community", c["community"] * 0.7 + t["agreeableness"] * 0.3 - 0.2)
    add("freedom", c["freedom"] * 0.6 + t["openness"] * 0.3 - 0.2)
    # wealth & class
    if wealth_tier <= 0:
        add("destitute", 0.9)
        add("frugal", 0.6)
        add("rough", 0.4)
    elif wealth_tier == 1:
        add("frugal", 0.5)
        add("working", 0.6)
    elif wealth_tier == 2:
        add("comfortable", 0.6)
    elif wealth_tier == 3:
        add("wealthy", 0.6)
        add("refined", 0.4)
    else:
        add("wealthy", 1.0)
        add("aristocratic", 0.7)
        add("refined", 0.7)
    if wealth_tier >= 3 and t["greed"] > 0.6:
        add("spendthrift", 0.4)
    # style tags used by the clothing engine
    add("practical", tags.get("hardworking", 0) * 0.4 + (0.3 if wealth_tier <= 1 else 0))
    add("casual", 0.3 + tags.get("modern", 0) * 0.3)
    add("rustic", 0.3 if culture in ("hearth", "frost", "verdant") and wealth_tier <= 2 else 0.0)
    add("outdoorsy", tags.get("adventurous", 0) * 0.4)
    add("elegant", tags.get("refined", 0) * 0.6 + (0.2 if t["creativity"] > 0.6 else 0))
    add("flashy", tags.get("outgoing", 0) * 0.3 + tags.get("spendthrift", 0) * 0.4 + (t["extraversion"] - 0.6) * 0.5)
    add("sporty", (t["risk"] - 0.5) * 0.6 + (0.2 if culture == "meridian" else 0) + (0.2 if age < 30 else 0))
    add("preppy", tags.get("disciplined", 0) * 0.3 + (0.35 if wealth_tier >= 2 and culture in ("meridian", "aurelian") else 0)
        + (0.15 if age < 30 else 0))
    add("trendy", tags.get("modern", 0) * 0.4 + (0.3 if age < 35 else 0) + tags.get("flashy", 0) * 0.2)
    add("rebellious", (t["impulsivity"] - 0.5) * 0.6 + (0.3 if age < 25 else 0) + tags.get("freedom", 0) * 0.2 - c["tradition"] * 0.3)
    add("punk", tags.get("rebellious", 0) * 0.4 + (0.3 if culture == "ashen" else 0))
    add("menacing", tags.get("aggressive", 0) * 0.5 + (0.3 if culture == "ashen" else 0))
    add("cozy", tags.get("calm", 0) * 0.4 + (0.2 if culture in ("frost", "hearth") else 0))
    add("quaint", tags.get("traditional", 0) * 0.4)
    add("bookish", tags.get("intellectual", 0) * 0.6)
    add("spiritual", tags.get("pious", 0) * 0.6)
    add("bohemian", tags.get("creative", 0) * 0.4 + tags.get("freedom", 0) * 0.3)
    add("natural", 0.4 if culture == "verdant" else (0.25 if culture == "elder" else 0.0))
    add("neat", tags.get("disciplined", 0) * 0.5)
    add("professional", tags.get("hardworking", 0) * 0.3 + (0.3 if wealth_tier >= 2 else 0))
    add("formal", tags.get("aristocratic", 0) * 0.6 + tags.get("refined", 0) * 0.3)
    add("cheerful", tags.get("funny", 0) * 0.4 + tags.get("calm", 0) * 0.2)
    # loners tire of company quickly; the gothic set (dark clothes, few friends) are mostly teens and young adults
    add("loner", (0.5 - t["extraversion"]) * 1.1 + (0.45 - t["agreeableness"]) * 0.5)
    if 13 <= age <= 32:
        add("gothic", (0.5 - t["extraversion"]) * 0.7 + tags.get("rebellious", 0) * 0.5 + tags.get("creative", 0) * 0.25
            + (t["openness"] - 0.5) * 0.4 - tags.get("traditional", 0) * 0.4 - 0.25)
    if "near_sighted" in traits:
        tags["_myopia"] = 1.0
    if profession:
        add("profession:" + profession, 1.0)
        if profession in ("noble", "executive", "banker"):
            add("formal", 0.4)
            add("aristocratic", 0.3)
        if profession in ("farmer", "shepherd", "lumberjack", "hunter", "beekeeper"):
            add("rustic", 0.4)
            add("outdoorsy", 0.4)
        if profession in ("guard", "soldier"):
            add("disciplined", 0.4)
            add("lawful", 0.6)
            add("martial", 0.6)
        if profession in ("musician",):
            add("musical", 0.6)
        if profession == "explorer":                 # explorers v2: the lodge's cartographers (see sim/explorers.py)
            add("adventurous", 0.3)
            add("curious", 0.2)
            add("outdoorsy", 0.4)
    if age < 13:
        tags["child"] = 1.0
    elif age < 18:
        tags["teen"] = 1.0
    elif age > 64:
        tags["elderly"] = 1.0
    if age < 18:
        tags.pop("flirtatious", None)        # never a trait of children
    return {k: round(v, 3) for k, v in tags.items() if v > 0.04}


def derive_values(temper, culture):
    c = dict(CULTURE_VALUES.get(culture, CULTURE_VALUES["hearth"]))
    v = {
        "honesty": clamp(0.4 + temper["agreeableness"] * 0.3 + temper["conscientiousness"] * 0.3 - temper["greed"] * 0.2),
        "loyalty": clamp(0.4 + c["community"] * 0.3 + temper["agreeableness"] * 0.2),
        "fairness": clamp(0.3 + temper["empathy"] * 0.4 + temper["agreeableness"] * 0.2),
        "piety": clamp(c["piety"] * 0.6 + temper["faith"] * 0.4),
        "wealth": clamp(c["wealth"] * 0.5 + temper["greed"] * 0.5),
        "tradition": clamp(c["tradition"] * 0.7 + (1 - temper["openness"]) * 0.3),
        "freedom": clamp(c["freedom"] * 0.6 + temper["openness"] * 0.4),
        "family": clamp(0.5 + temper["agreeableness"] * 0.2 + c["community"] * 0.2),
        "honor": clamp(c["honor"] * 0.7 + temper["conscientiousness"] * 0.3),
        "modesty": clamp(c["modesty"] * 0.7 + (1 - temper["extraversion"]) * 0.3),
        "violence": clamp(0.1 + temper["aggression"] * 0.5 - temper["empathy"] * 0.3),
        "knowledge": clamp(0.2 + temper["intellect"] * 0.5 + temper["openness"] * 0.3),
        "beauty": clamp(0.3 + temper["creativity"] * 0.4 + temper["openness"] * 0.2),
    }
    return {k: round(x, 3) for k, x in v.items()}


def derive_stats(temper, health, age, sex, phen):
    """Core stats 0..1 used by AI weighting: self_control is the key brake on impulses."""
    adult = clamp(age / 18.0)
    old = clamp((age - 55) / 40.0)
    st = {
        "strength": clamp((0.35 + phen.get("build", 0) * 0.2 + health["fitness"] * 0.3 + (0.12 if sex == "m" else 0)) * (0.3 + 0.7 * adult) * (1 - old * 0.5)),
        "agility": clamp((0.4 + health["fitness"] * 0.4 - phen.get("body_fat", 0.2) * 0.4) * (0.5 + 0.5 * adult) * (1 - old * 0.6)),
        "endurance": clamp(0.35 + health["fitness"] * 0.5 - old * 0.3),
        "intelligence": clamp(0.25 + temper["intellect"] * 0.6 + temper["openness"] * 0.15),
        "charisma": clamp(0.25 + temper["extraversion"] * 0.35 + temper["humor"] * 0.2 + temper["agreeableness"] * 0.15),
        "perception": clamp(0.4 + temper["openness"] * 0.2 + (1 - old) * 0.2 - (0.15 if "near_sighted" in phen.get("traits", []) else 0)),
        "self_control": clamp(0.25 + temper["conscientiousness"] * 0.4 + (1 - temper["impulsivity"]) * 0.35 + adult * 0.1 - 0.1),
        "courage": clamp(0.25 + temper["risk"] * 0.35 + (1 - temper["neuroticism"]) * 0.3 + temper["aggression"] * 0.1),
        "empathy": clamp(temper["empathy"] * 0.7 + temper["agreeableness"] * 0.3),
        "willpower": clamp(0.3 + temper["conscientiousness"] * 0.4 + (1 - temper["neuroticism"]) * 0.3),
    }
    return {k: round(v, 3) for k, v in st.items()}


def derive_interests(rng, tags, culture, profession):
    weights = {}
    for it in INTERESTS:
        weights[it] = rng.random() * 0.4
    if tags.get("musical"):
        weights["music"] += tags["musical"]
    if tags.get("bookish") or tags.get("intellectual"):
        weights["books"] += 0.6
        weights["history"] += 0.3
    if tags.get("romantic"):
        weights["romance"] += 0.6
    if tags.get("pious"):
        weights["religion"] += 0.7
    if tags.get("greedy") or tags.get("wealthy"):
        weights["money"] += 0.5
    if tags.get("outdoorsy") or tags.get("rustic"):
        weights["nature"] += 0.5
        weights["fishing"] += 0.3
        weights["hunting"] += 0.3
    if tags.get("flashy") or tags.get("trendy"):
        weights["fashion"] += 0.6
    if tags.get("aggressive"):
        weights["fighting"] += 0.5
    if tags.get("impulsive"):
        weights["gambling"] += 0.4
        weights["drinking"] += 0.3
    if culture == "iron" or culture == "meridian":
        weights["machines"] += 0.4
    if profession in ("farmer", "florist", "beekeeper"):
        weights["gardening"] += 0.6
    top = sorted(weights.items(), key=lambda kv: -kv[1])[:5]
    return {k: round(min(1.0, v), 3) for k, v in top}


def skills_for(rng, profession, age, temper):
    from ..sim.player import SKILLS
    yrs = max(0.0, age - 14.0)
    sk = {s: round(clamp(rng.random() * 0.15 + temper["intellect"] * 0.05), 3) for s in SKILLS}
    main = PROF_SKILL.get(profession)
    if main:
        sk[main] = round(clamp(0.25 + min(0.6, yrs * 0.025) + temper["conscientiousness"] * 0.15), 3)
    if profession in ("guard", "soldier", "hunter"):
        sk["melee"] = max(sk["melee"], 0.45)
        sk["firearm"] = max(sk["firearm"], 0.3)
        sk["bow"] = max(sk["bow"], 0.3)
    if profession in ("musician",):
        sk["music"] = max(sk["music"], 0.6)
    if profession in ("explorer", "hunter", "fisher"):
        sk["survival"] = max(sk.get("survival", 0.0), 0.45 + min(0.35, yrs * 0.02))
    sk["speech"] = round(clamp(sk["speech"] + temper["extraversion"] * 0.3), 3)
    sk["stealth"] = round(clamp(sk["stealth"] + (1 - temper["extraversion"]) * 0.2 + temper["impulsivity"] * 0.1), 3)
    return sk


def attraction(a, b):
    """Visual attraction of person a toward b (0..1) from b's looks and a's tastes.  Adults only."""
    if a.get("age", 0) < 18 or b.get("age", 0) < 18:
        return 0.0
    pa, pb = a["phen"], b["phen"]
    pref = a.get("orientation", "hetero")
    if pref == "hetero" and pa["sex"] == pb["sex"]:
        return 0.0
    if pref == "homo" and pa["sex"] != pb["sex"]:
        return 0.0
    face = pb["face"]
    sym = 1.0 - min(1.0, (abs(face.get("eye_tilt", 0)) + abs(face.get("nose_w", 0)) * 0.5) / 2.0)
    fit = 1.0 - min(1.0, abs(pb["body_fat"] - (0.16 if pb["sex"] == "m" else 0.24)) * 3)
    groom = b.get("hygiene", 0.7)
    style = b.get("style_score", 0.5)
    taste = a.get("taste_seed", 0.5)
    # people find some features attractive by personal taste (seeded) rather than a single ideal
    taste_bonus = 1.0 - abs(taste - pb.get("skin_l", 0.5)) * 0.4
    age_gap = abs(a["age"] - b["age"])
    age_pen = clamp(age_gap / 25.0) * 0.4
    v = 0.15 + sym * 0.25 + fit * 0.2 + groom * 0.15 + style * 0.15 + taste_bonus * 0.15 - age_pen
    return round(clamp(v), 3)
