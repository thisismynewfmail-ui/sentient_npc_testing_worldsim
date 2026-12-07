"""Your favourite NPC on the main menu: animated, aware of you and of the time you've been away.

The menu has no running world, so this works from the profile snapshot that
was saved when you chose a favourite (appearance, persona, backstory, how they
feel about you).  Replies use the LLM brain when it is reachable and an
in-character template engine otherwise.
"""
import random
import time

from .llm import extract_json


def _away_phrase(last):
    if not last:
        return None
    dt = time.time() - last
    if dt < 600:
        return "back so soon"
    if dt < 6 * 3600:
        return "it's been a few hours"
    if dt < 3 * 86400:
        return "it's been a while"
    return "it's been ages"


def greeting(app):
    fav = app.profile.get("favorite")
    if not fav:
        return None
    rng = random.Random()
    last = app.profile.get("last_seen")
    away = _away_phrase(last)
    rel = fav.get("rel", {})
    warm = rel.get("like", 0) + rel.get("romance", 0)
    lines = []
    if away == "back so soon":
        lines = ["Back already? I knew you'd miss me.", "Forgot something?"]
    elif away in ("it's been ages", "it's been a while"):
        lines = ["There you are! I was starting to worry.", "You've been gone %s... I kept thinking about you." % ("forever" if away == "it's been ages" else "a while"),
                 "Well, look who finally came back."]
    else:
        lines = ["Hey you.", "Ready for another day out there?", "I saved you a seat."]
    if warm > 0.9:
        lines.append("I missed you.")
    app.profile["last_seen"] = time.time()
    app.save_profile()
    return {"say": rng.choice(lines), "emotion": "joy" if warm > 0.3 else "curiosity", "anim": "wave"}


def menu_reply(app, text):
    fav = app.profile.get("favorite")
    if not fav:
        return {"say": "", "emotion": None}
    if not text:
        return greeting(app) or {"say": ""}
    persona = ", ".join(sorted(fav.get("persona", {}), key=lambda k: -fav["persona"][k])[:8])
    system = ("You are %s, a %d-year-old %s. Personality: %s. Backstory: %s. You are waiting with the player on the title screen "
              "before they return to your world; you know them (like %.2f, romance %.2f). Reply in character, warmly or not as fits you, "
              "1-2 sentences, no explicit content. Reply as JSON {\"say\": str, \"emotion\": one of joy,sadness,anger,surprise,affection,"
              "embarrassment,curiosity, \"anim\": one of wave,laugh,shrug,nod,think,blush,hug}." %
              (fav.get("name"), int(fav.get("age", 25)), fav.get("profession") or "townsperson", persona, fav.get("backstory", ""),
               fav.get("rel", {}).get("like", 0), fav.get("rel", {}).get("romance", 0)))
    res = None
    if app.settings.get("llm", {}).get("enabled", True):
        r = app.llm.chat_sync([{"role": "system", "content": system}, {"role": "user", "content": text}], max_tokens=160, json_mode=True)
        if r:
            j = extract_json(r.get("text"))
            if j and j.get("say"):
                res = {"say": str(j["say"])[:300], "emotion": j.get("emotion"), "anim": j.get("anim", "nod")}
            elif r.get("text"):
                res = {"say": r["text"].strip().split("\n")[0][:300], "emotion": None, "anim": "nod"}
    if res is None:
        from .social import classify
        rng = random.Random()
        intent = classify(text)
        first = fav.get("first") or fav.get("name", "")
        table = {
            "greet": ["Hi! Ready to head back in?", "Hello again!"], "name": ["It's me, %s. Don't tell me you forgot!" % first],
            "feel": ["Better now that you're here.", "A little restless. The world doesn't wait, you know."],
            "compliment": ["Stop it, you'll make me blush.", "Flatterer."], "flirt": ["Maybe once we're back in town...", "You're sweet."],
            "insult": ["Wow. Okay.", "Rude."], "bye": ["Don't keep me waiting too long.", "See you inside."],
            "thanks": ["Any time."], "chat": ["Mm-hm. Tell me more when we're back.", "Ha, you always say the strangest things.",
                                              "Let's go - the town's waking up without us."]}
        res = {"say": rng.choice(table.get(intent, table["chat"])), "emotion": {"compliment": "embarrassment", "insult": "anger",
                                                                                "flirt": "affection"}.get(intent, "joy"),
               "anim": {"compliment": "blush", "insult": "shrug", "flirt": "blush", "bye": "wave", "greet": "wave"}.get(intent, "nod")}
    return res
