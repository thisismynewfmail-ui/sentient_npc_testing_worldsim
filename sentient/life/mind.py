"""The mind: needs, emotions (with sources), mood, memories, relationships and thoughts.

Emotions are discrete and decay over time; every contribution records its
source (who / what, where, why) so the NPC can report it ("I'm uneasy -
Jorek grabbed my arm in the middle of the market") and the brain can act on
it (leave, confront, hide, seek comfort).  Appraisal follows the OCC idea:
an event is judged against goals (needs), standards (values, culture,
modesty, privacy) and attitudes (relationships).
"""
import math
import random

from ..core.rng import clamp
from .memory import MemoryStore, PlaceMap, Intentions, GAME_DAY

PRIVATE_KINDS = ("talk", "uncanny", "intimacy", "met")

NEEDS = ["social", "fun", "comfort", "safety", "purpose", "affection", "spirituality", "beauty", "privacy", "autonomy", "money"]
EMOTIONS = ["joy", "sadness", "anger", "fear", "disgust", "surprise", "shame", "embarrassment", "affection", "trust", "boredom",
            "curiosity", "pride", "guilt", "jealousy", "loneliness", "contentment", "discomfort", "attraction", "anxiety", "grief",
            "gratitude", "hope"]
VALENCE = {"joy": 1, "sadness": -1, "anger": -0.8, "fear": -1, "disgust": -0.8, "surprise": 0.1, "shame": -0.9, "embarrassment": -0.6,
           "affection": 0.9, "trust": 0.5, "boredom": -0.4, "curiosity": 0.3, "pride": 0.7, "guilt": -0.7, "jealousy": -0.7,
           "loneliness": -0.7, "contentment": 0.8, "discomfort": -0.6, "attraction": 0.5, "anxiety": -0.7, "grief": -1, "gratitude": 0.8,
           "hope": 0.6}
AROUSAL = {"joy": 0.5, "sadness": -0.4, "anger": 0.9, "fear": 0.9, "disgust": 0.4, "surprise": 0.8, "shame": 0.3, "embarrassment": 0.5,
           "affection": 0.2, "trust": -0.2, "boredom": -0.6, "curiosity": 0.4, "pride": 0.4, "guilt": 0.1, "jealousy": 0.6,
           "loneliness": -0.3, "contentment": -0.4, "discomfort": 0.4, "attraction": 0.5, "anxiety": 0.7, "grief": -0.2, "gratitude": 0.2,
           "hope": 0.3}
HALF_LIFE = {"surprise": 15, "anger": 240, "fear": 120, "joy": 300, "sadness": 900, "disgust": 200, "shame": 400, "embarrassment": 180,
             "grief": 6000, "guilt": 1500, "affection": 600, "trust": 3000, "pride": 600}
# Feelings pull against each other: feeling X (by amount a) damps each listed feeling by up to a * weight.
# Shame and embarrassment keep joy, pride and contentment down; fear and grief smother good cheer; joy and
# company ease sadness and loneliness, and so on.
OPPOSE = {
    "shame": {"joy": 0.9, "pride": 1.0, "contentment": 0.8, "affection": 0.45, "hope": 0.4, "attraction": 0.4, "trust": 0.2},
    "embarrassment": {"joy": 0.6, "pride": 0.8, "contentment": 0.6, "affection": 0.25, "attraction": 0.3},
    "guilt": {"joy": 0.6, "pride": 0.8, "contentment": 0.6},
    "fear": {"joy": 0.8, "contentment": 0.9, "trust": 0.5, "curiosity": 0.5, "boredom": 0.9, "affection": 0.3, "attraction": 0.5},
    "anxiety": {"contentment": 0.7, "joy": 0.4, "boredom": 0.4},
    "sadness": {"joy": 0.9, "contentment": 0.7, "hope": 0.4, "pride": 0.3, "curiosity": 0.3},
    "grief": {"joy": 1.0, "contentment": 0.9, "hope": 0.5, "pride": 0.4, "attraction": 0.6, "boredom": 0.5},
    "anger": {"affection": 0.6, "joy": 0.6, "contentment": 0.7, "trust": 0.5, "attraction": 0.4},
    "disgust": {"affection": 0.5, "attraction": 0.7, "joy": 0.3},
    "loneliness": {"contentment": 0.6, "joy": 0.4},
    "jealousy": {"contentment": 0.6, "trust": 0.5, "joy": 0.4},
    "joy": {"sadness": 0.6, "loneliness": 0.5, "boredom": 0.7, "anxiety": 0.3, "grief": 0.1},
    "contentment": {"anxiety": 0.4, "boredom": 0.3, "discomfort": 0.3},
    "affection": {"loneliness": 0.6, "anger": 0.3, "sadness": 0.2},
    "pride": {"shame": 0.4, "embarrassment": 0.4},
    "trust": {"fear": 0.3, "anxiety": 0.3},
    "gratitude": {"anger": 0.4, "sadness": 0.2},
    "hope": {"sadness": 0.3, "anxiety": 0.2},
    "curiosity": {"boredom": 0.7},
    "boredom": {"curiosity": 0.3, "joy": 0.2},
}


class Mind:
    def __init__(self, rng=None):
        self.needs = {n: 0.7 for n in NEEDS}
        self.emotions = {}            # name -> intensity
        self.sources = {}             # name -> list of {src, why, w, t, where}
        self.memories = []            # episodic memories
        self.rel = {}                 # other id -> relationship
        self.thoughts = []            # recent thoughts [(t, text)]
        self.beliefs = {}             # topic -> stance -1..1
        self.goals = []               # long term goals
        self.opinions = {}            # thing -> -1..1 (places, items, styles)
        self.favorites = {}           # kind -> item description (favourite stick, special rock, song...)
        self.stress = 0.1
        self.rng = rng or random.Random()
        # structured memory (see life/memory.py): episodes indexed by sketch vectors, a map of places,
        # weighted intentions, and the company meter (social battery + time spent alone)
        self.mem = MemoryStore(self.memories)
        self.places = PlaceMap()
        self.intents = Intentions()
        self.company = 0.8            # social battery: 1 = glad of company .. 0 = had enough of people
        self.alone_t = 0.0            # clock seconds since they last had company
        # how strongly this person feels each emotion (from temperament; see set_persona) and the resting
        # level some feelings settle back to instead of zero (a cheerful soul is a little content at rest)
        self.react = {}
        self.baseline = {}
        self._habit = {}              # (emotion, reason) -> [last time, recent amount]: the same thing again moves us less
        self._clock = 0.0             # the mind's own running time (advanced by decay), for habituation

    # ------------------------------------------------------------------ emotions
    def set_persona(self, temper=None, tags=None, values=None):
        """Tune emotional reactivity and resting levels to the person's temperament, so feelings fit who they are."""
        tp = temper or {}
        tg = tags or {}
        vl = values or {}
        ext, neu, agr = tp.get("extraversion", 0.5), tp.get("neuroticism", 0.5), tp.get("agreeableness", 0.5)
        r = {}
        for e in EMOTIONS:
            v = VALENCE.get(e, 0)
            r[e] = (0.75 + ext * 0.5) if v > 0.3 else (0.65 + neu * 0.7) if v < -0.3 else 1.0
        r["shame"] = r["embarrassment"] = (0.5 + vl.get("modesty", 0.5) * 0.6 + tg.get("shy", 0) * 0.3 - tg.get("proud", 0) * 0.15
                                           + neu * 0.2)
        r["anger"] = 0.55 + tp.get("aggression", 0.5) * 0.8 - agr * 0.2
        r["fear"] = 0.6 + neu * 0.6 + tg.get("cautious", 0) * 0.2 - tg.get("adventurous", 0) * 0.2
        r["affection"] = r["attraction"] = 0.6 + tp.get("romance", 0.5) * 0.4 + agr * 0.2
        r["joy"] = 0.7 + ext * 0.35 + tg.get("cheerful", 0) * 0.2
        r["curiosity"] = 0.6 + tp.get("openness", 0.5) * 0.7
        r["boredom"] = 0.6 + tg.get("impulsive", 0) * 0.4 + tg.get("adventurous", 0) * 0.2
        r["loneliness"] = 0.5 + ext * 0.6 - tg.get("loner", 0) * 0.3
        self.react = {k: round(max(0.25, min(1.6, v)), 3) for k, v in r.items()}
        self.baseline = {k: round(v, 3) for k, v in {
            "contentment": max(0.0, 0.08 + tg.get("calm", 0) * 0.12 + tg.get("cheerful", 0) * 0.12 - neu * 0.08),
            "anxiety": max(0.0, (neu - 0.55) * 0.3 + tg.get("anxious", 0) * 0.1),
            "curiosity": max(0.0, (tp.get("openness", 0.5) - 0.55) * 0.2),
        }.items() if v > 0.01}

    def feel(self, emo, amount, src=None, why="", where=None, t=0.0):
        if amount == 0:
            return
        if amount > 0:
            if VALENCE.get(emo, 0) >= 0.3 or emo == "surprise":
                # good things (and surprises) lose their shine when they keep coming: the more of the same we
                # have had in the last minute or so, the less each new dose adds.  Bad feelings don't wear off
                # like that - a pointed gun, or days alone, keep hurting - they are held in check by decay,
                # saturation and the balance with everything else instead
                now = self._clock
                key = (emo, why)
                h = self._habit.get(key)
                if h is None:
                    h = self._habit[key] = [now, 0.0]
                    if len(self._habit) > 160:
                        for k2 in sorted(self._habit, key=lambda k: self._habit[k][0])[:60]:
                            self._habit.pop(k2, None)
                recent = h[1] * 0.5 ** (max(0.0, now - h[0]) / 60.0)
                h[0], h[1] = now, recent + amount
                amount /= 1.0 + recent / 0.25
            amount *= self.react.get(emo, 1.0)      # each temperament feels some things more strongly than others
        cur = self.emotions.get(emo, 0.0)
        # saturating: the stronger a feeling already is, the less more of the same adds
        new = clamp(cur + amount * (1.0 - cur) ** 1.3 if amount > 0 else cur + amount)
        self._set(emo, cur, new, amount, src, why, where, t)

    def approach(self, emo, level, rate, src=None, why="", where=None, t=0.0):
        """A feeling that belongs to a situation (shame at being seen half-dressed, say) rises toward the level the
        situation calls for - scaled by temperament - rather than piling up for as long as it lasts.  rate is the
        share of the gap closed per call.  It never pushes a feeling down: decay does that once things change."""
        level = clamp(level * self.react.get(emo, 1.0))
        cur = self.emotions.get(emo, 0.0)
        if level <= cur + 1e-4:
            return
        self._set(emo, cur, cur + (level - cur) * rate, (level - cur) * rate, src, why, where, t)

    def _set(self, emo, cur, new, amount, src, why, where, t):
        self.emotions[emo] = new
        if amount > 0:
            for other, w in OPPOSE.get(emo, {}).items():
                if other in self.emotions:
                    self.emotions[other] = max(0.0, self.emotions[other] * (1.0 - min(0.9, amount * w * 1.5)))
            self._balance()
        lst = self.sources.setdefault(emo, [])
        lst.append({"src": src, "why": why, "w": round(amount, 3), "t": round(t, 1), "where": where})
        if len(lst) > 6:
            del lst[0]
        if emo in ("fear", "anger", "anxiety", "shame", "discomfort"):
            self.stress = clamp(self.stress + amount * 0.3)

    def _balance(self):
        """Strong bad feelings leave little room for good ones (and the reverse, more gently): nobody is
        consumed by shame and glowing with joy at the same moment."""
        negs = [(k, v) for k, v in self.emotions.items() if VALENCE.get(k, 0) <= -0.5]
        neg = max([v for _, v in negs] or [0.0])
        pos = max([v for k, v in self.emotions.items() if VALENCE.get(k, 0) >= 0.5] or [0.0])
        cap_pos = 1.0 - 0.75 * neg
        if pos > cap_pos:
            f = cap_pos / pos
            for k in list(self.emotions):
                if VALENCE.get(k, 0) >= 0.5:
                    self.emotions[k] *= f
        cap_neg = 1.0 - 0.45 * pos
        neg2 = max([v for k, v in negs if k != "grief"] or [0.0])        # grief is never trimmed (nor measured here)
        if neg2 > cap_neg:
            f = cap_neg / neg2
            for k in list(self.emotions):
                if VALENCE.get(k, 0) <= -0.5 and k != "grief":
                    self.emotions[k] *= f

    def decay(self, dt):
        self._clock += dt
        # a feeling that lasts keeps pressing on its opposites for as long as it lasts: shame that won't go away
        # keeps joy and affection down, real happiness eases loneliness - not only at the moment it arrives
        if dt > 0:
            press = {}
            for e, v in self.emotions.items():
                if v >= 0.15:
                    for o, w in OPPOSE.get(e, {}).items():
                        press[o] = press.get(o, 0.0) + v * w
            for o, pr in press.items():
                if o in self.emotions:
                    self.emotions[o] *= math.exp(-pr * dt / 30.0)
        for k in list(self.emotions.keys()):
            hl = HALF_LIFE.get(k, 400)
            base = self.baseline.get(k, 0.0)
            self.emotions[k] = base + (self.emotions[k] - base) * 0.5 ** (dt / hl)
            if self.emotions[k] < 0.01 and k not in self.baseline:
                del self.emotions[k]
                self.sources.pop(k, None)
        for k, base in self.baseline.items():
            if k not in self.emotions and base > 0.01:
                self.emotions[k] = base * (1.0 - 0.5 ** (dt / 600.0))     # drifts back to the resting level
        self._balance()
        self.stress = max(0.0, self.stress - dt * 0.0015)

    def mood(self):
        v = a = 0.0
        for k, x in self.emotions.items():
            v += VALENCE.get(k, 0) * x
            a += AROUSAL.get(k, 0) * x
        nv = sum((self.needs[n] - 0.5) for n in self.needs) / len(self.needs)
        return clamp(0.5 + v * 0.35 + nv * 0.4), clamp(0.35 + a * 0.4)

    def dominant(self, n=3):
        return sorted(((k, round(v, 3)) for k, v in self.emotions.items() if v > 0.05), key=lambda kv: -kv[1])[:n]

    def expression(self):
        """Facial expression for the client: (name, intensity)."""
        dom = self.dominant(1)
        if not dom:
            v, a = self.mood()
            return ("content", 0.3) if v > 0.55 else ("neutral", 0.0) if v > 0.4 else ("sad", 0.3)
        k, x = dom[0]
        mapping = {"joy": "happy", "contentment": "content", "affection": "smitten", "attraction": "smitten", "sadness": "sad",
                   "grief": "crying", "loneliness": "sad", "anger": "angry", "jealousy": "angry", "fear": "scared", "anxiety": "worried",
                   "disgust": "disgusted", "discomfort": "uneasy", "surprise": "surprised", "shame": "ashamed", "embarrassment": "blushing",
                   "guilt": "ashamed", "boredom": "bored", "curiosity": "curious", "pride": "proud", "trust": "content",
                   "gratitude": "happy", "hope": "content"}
        return mapping.get(k, "neutral"), x

    # ------------------------------------------------------------------ needs
    def tick_needs(self, dt_hours, ctx):
        """Psychological needs decay per game hour; ctx carries situation flags."""
        n = self.needs
        n["social"] = clamp(n["social"] - 0.035 * dt_hours * (1.4 if ctx.get("extravert") else 0.8) + (0.25 * dt_hours if ctx.get("socialising") else 0))
        n["fun"] = clamp(n["fun"] - 0.03 * dt_hours + (0.3 * dt_hours if ctx.get("leisure") else 0) - (0.02 * dt_hours if ctx.get("working") else 0))
        n["comfort"] = clamp(n["comfort"] + (0.2 if ctx.get("sitting") or ctx.get("sleeping") else -0.02) * dt_hours
                             - (0.1 * dt_hours if ctx.get("cold") or ctx.get("wet") else 0))
        n["safety"] = clamp(n["safety"] + (0.15 * dt_hours if not ctx.get("threat") else -0.6 * dt_hours))
        n["purpose"] = clamp(n["purpose"] - 0.02 * dt_hours + (0.2 * dt_hours if ctx.get("working") else 0))
        n["affection"] = clamp(n["affection"] - 0.02 * dt_hours + (0.3 * dt_hours if ctx.get("with_loved") else 0))
        n["spirituality"] = clamp(n["spirituality"] - 0.01 * dt_hours * ctx.get("piety", 0.5) + (0.4 * dt_hours if ctx.get("praying") else 0))
        n["beauty"] = clamp(n["beauty"] * 0.98 + ctx.get("beauty", 0.4) * 0.02)
        n["privacy"] = clamp(n["privacy"] + (0.1 if ctx.get("private") else -0.015) * dt_hours)
        n["autonomy"] = clamp(n["autonomy"] + 0.01 * dt_hours - (0.05 * dt_hours if ctx.get("ordered") else 0))
        n["money"] = clamp(ctx.get("money_ok", 0.5))
        if n["social"] < 0.25:
            self.feel("loneliness", 0.02 * dt_hours * 10, None, "no one to talk to")
        if n["fun"] < 0.2:
            self.feel("boredom", 0.02 * dt_hours * 10, None, "nothing interesting is happening")

    # ------------------------------------------------------------------ relationships
    def rel_of(self, oid):
        r = self.rel.get(oid)
        if r is None:
            r = {"like": 0.0, "trust": 0.3, "attraction": 0.0, "romance": 0.0, "familiarity": 0.0, "fear": 0.0, "respect": 0.3,
                 "kin": None, "tags": [], "last": 0.0, "n": 0}
            self.rel[oid] = r
        return r

    def adjust(self, oid, **kw):
        r = self.rel_of(oid)
        for k, v in kw.items():
            if k in ("like",):
                r[k] = clamp(r[k] + v, -1.0, 1.0)
            elif k in r and isinstance(r[k], float):
                r[k] = clamp(r[k] + v)
        r["n"] += 1
        tags = set(r["tags"])
        if r["like"] > 0.45 and r["familiarity"] > 0.3:
            tags.add("friend")
        if r["like"] < -0.4:
            tags.add("enemy" if r["like"] < -0.65 else "rival")
            tags.discard("friend")
        if r["romance"] > 0.55:
            tags.add("love")
        r["tags"] = sorted(tags)
        return r

    # ------------------------------------------------------------------ memory & thoughts
    def remember(self, t, kind, text, who=None, where=None, valence=0.0, importance=0.3, tags=(), about=None, place=None,
                 src="self", conf=1.0):
        """Store an experience (returns the memory record).  Big personal news becomes an urge to tell someone."""
        m = self.mem.add(t, kind, text, who, where, valence, importance, tags=tags, about=about, place=place, src=src, conf=conf)
        if src == "self" and abs(valence) >= 0.45 and importance >= 0.45 and kind not in PRIVATE_KINDS and "private" not in (tags or ()):
            self.intents.add("tell", min(1.0, importance * abs(valence) * 1.3), t, about=m["id"], ttl=GAME_DAY * 2)
        return m

    def recall(self, who=None, kind=None, n=5):
        """Most recent memories involving someone and/or of a kind (newest first)."""
        return self.mem.recent(who, kind, n)

    def recall_relevant(self, text="", who=None, k=5, now=0.0, tags=(), kind=None, place=None):
        """The memories most relevant to a situation, a topic or a person (strengthens what is recalled)."""
        return self.mem.search(text, who=who, kind=kind, tags=tags, place=place, k=k, now=now)

    def think(self, t, text):
        if self.thoughts and self.thoughts[-1][1] == text:
            return
        self.thoughts.append((round(t, 1), text))
        if len(self.thoughts) > 24:
            del self.thoughts[0]

    def explain(self, emo):
        srcs = self.sources.get(emo) or []
        out = []
        for s in reversed(srcs):
            w = s.get("why")
            if w and w not in out:
                out.append(w)
            if len(out) >= 3:
                break
        return out

    def to_json(self):
        return {"needs": {k: round(v, 3) for k, v in self.needs.items()}, "emotions": {k: round(v, 3) for k, v in self.emotions.items()},
                "sources": self.sources, "memories": self.memories, "rel": self.rel, "thoughts": self.thoughts, "beliefs": self.beliefs,
                "goals": self.goals, "opinions": self.opinions, "favorites": self.favorites, "stress": round(self.stress, 3),
                "places": self.places.places, "intents": self.intents.items, "company": round(self.company, 3),
                "alone_t": round(self.alone_t, 1)}

    @classmethod
    def from_json(cls, d):
        m = cls()
        if not d:
            return m
        m.needs.update(d.get("needs", {}))
        m.emotions = d.get("emotions", {})
        m.sources = d.get("sources", {})
        m.memories = d.get("memories", [])
        m.mem = MemoryStore(m.memories)
        m.places = PlaceMap(d.get("places"))
        m.intents = Intentions(d.get("intents"))
        m.company = d.get("company", 0.8)
        m.alone_t = d.get("alone_t", 0.0)
        m.rel = d.get("rel", {})
        m.thoughts = [tuple(x) for x in d.get("thoughts", [])]
        m.beliefs = d.get("beliefs", {})
        m.goals = d.get("goals", [])
        m.opinions = d.get("opinions", {})
        m.favorites = d.get("favorites", {})
        m.stress = d.get("stress", 0.1)
        return m


# ---------------------------------------------------------------------------
# appraisal helpers used by perception and the brain
def appraise_touch(npc, ev, toucher, privacy, now):
    """Interpret a touch sensation.  Returns (reaction, intensity) and updates emotions.

    reaction: 'welcome', 'tolerate', 'uncomfortable', 'violated', 'pain'
    """
    m = npc.mind
    kind = ev["kind"]
    region = ev["region"]
    intimate = ev["intimate"]
    inten = ev["intensity"]
    who = toucher.get("id") if toucher else None
    name = toucher.get("name", "someone") if toucher else "something"
    rel = m.rel_of(who) if who else None
    love = rel["romance"] if rel else 0.0
    like = rel["like"] if rel else 0.0
    partner = rel is not None and ("love" in rel["tags"] or rel.get("kin") == "spouse")
    modest = npc.values.get("modesty", 0.5)
    public = privacy in ("outdoors", "public", "staff")
    where = privacy
    if kind in ("pain", "impact", "hit"):
        m.feel("fear", 0.25 * inten, who, "%s hurt my %s" % (name, region.replace("_", " ")), where, now)
        m.feel("anger", 0.35 * inten * (0.5 + npc.tags.get("aggressive", 0)), who, "%s attacked me" % name, where, now)
        if who:
            m.adjust(who, like=-0.25, trust=-0.3, fear=0.2)
        return "pain", inten
    welcome = 0.1 + like * 0.4 + love * 0.6 + rel["trust"] * 0.2 if rel else -0.2
    if kind in ("hug", "caress", "kiss", "hold_hand"):
        welcome -= 0.1
    if intimate:
        # touching chest/pelvis/buttocks is only welcome from a partner, and never in public for most people
        welcome = (love * 0.9 + (0.3 if partner else -0.6)) - (modest * 0.8 + 0.4 if public else 0.0)
    if region in ("hands", "upper_arms", "back", "forearms") and not intimate:
        welcome += 0.25
    if welcome > 0.35:
        m.feel("affection", 0.2 * inten + 0.05, who, "%s %s me" % (name, {"hug": "hugged", "kiss": "kissed"}.get(kind, "touched")), where, now)
        m.feel("joy", 0.1, who, "a tender moment", where, now)
        m.adjust(who, like=0.03, romance=0.02 if love > 0.3 else 0.0, familiarity=0.02)
        m.needs["affection"] = clamp(m.needs["affection"] + 0.1)
        return "welcome", welcome
    if welcome > -0.05:
        m.feel("surprise", 0.15, who, "%s touched me" % name, where, now)
        return "tolerate", welcome
    if intimate or welcome < -0.45:
        why = "%s touched my %s%s" % (name, region.replace("_", " "), " in public" if public else "")
        m.feel("disgust", min(1.0, 0.45 + inten * 0.5), who, why, where, now)
        m.feel("discomfort", min(1.0, 0.5 + inten * 0.4), who, why, where, now)
        m.feel("anger", 0.3 * (0.5 + npc.tags.get("aggressive", 0) + npc.tags.get("proud", 0) * 0.3), who, why, where, now)
        m.feel("fear", 0.15 * (0.5 + npc.tags.get("anxious", 0)), who, why, where, now)
        if public:
            m.feel("embarrassment", 0.3, who, "it happened in front of everyone", where, now)
        if who:
            m.adjust(who, like=-0.35, trust=-0.4, romance=-0.2, fear=0.1)
        m.remember(now, "violation", why, who, where, -0.9, 0.9)
        return "violated", -welcome
    m.feel("discomfort", 0.3, who, "%s touched me without asking" % name, where, now)
    if who:
        m.adjust(who, like=-0.08, trust=-0.1)
    return "uncomfortable", -welcome


def appraise_exposed(npc, s, ex, now):
    """Seeing someone without their clothes on is a strong thing to see, and people take it very differently:
    the modest are mortified, the prudish and devout disgusted, the kind worried for them, the cheeky amused,
    the curious can't look away.  What they feel drives what they do (look away, scold, offer a coat, laugh,
    gossip, fetch a guard) - see Brain.candidates."""
    m = npc.mind
    tid, name = s["id"], s.get("name") or "someone"
    public = bool(s.get("public"))
    k = min(1.0, ex * (1.0 if public else 0.6) * 1.4)
    tg, vl = npc.tags, npc.values
    prude = vl.get("modesty", 0.5)
    pious = tg.get("pious", 0.0)
    kind = max(tg.get("kind", 0.0), tg.get("agreeable", 0.0))
    cheeky = max(tg.get("impulsive", 0.0), tg.get("rebellious", 0.0), tg.get("rude", 0.0)) + (0.3 if npc.age < 18 else 0.0)
    r = m.rel.get(tid) or {}
    close = bool(r.get("kin")) or r.get("like", 0.0) > 0.35 or r.get("romance", 0.0) > 0.4
    first = now - (m.__dict__.setdefault("exposed_t", {}).get(tid, -1e9)) > 120.0
    m.exposed_t[tid] = now
    if first:
        m.feel("surprise", 0.25 + 0.35 * k, tid, "%s is going about with hardly anything on" % name, None, now)
    m.feel("embarrassment", 0.10 * k * (0.4 + prude * 1.2 + tg.get("shy", 0.0) * 0.6), tid, "I can see %s like that" % name, None, now)
    if prude > 0.55 or pious > 0.3:
        m.feel("disgust", 0.07 * k * (prude + pious), tid, "such shamelessness from %s" % name, None, now)
        if public:
            m.feel("anger", 0.03 * k * (prude + pious + tg.get("lawful", 0.0)), tid, "%s has no decency" % name, None, now)
    if kind > 0.3 or close:
        m.feel("anxiety", 0.04 * k * (kind + (0.5 if close else 0.0)), tid, "is %s all right?" % name, None, now)
    if cheeky > 0.4:
        m.feel("joy", 0.03 * k * cheeky, tid, "the sight of %s half-dressed" % name, None, now)
    m.feel("curiosity", 0.05 * k * (0.5 + tg.get("curious", 0.0)), tid, "what happened to %s's clothes?" % name, None, now)
    if npc.age >= 18 and s.get("age", 30) >= 18 and r.get("attraction", 0.0) > 0.3 and not s.get("displayed"):
        m.feel("attraction", 0.02 * k, tid, "seeing %s" % name, None, now)          # adults only, and nothing more
    npc.d.setdefault("exposed_seen", {})[tid] = [round(now, 1), round(ex, 2), bool(public)]
    # a story worth telling (once a day per person): it goes round town as gossip
    told = npc.d.setdefault("exposed_told", {})
    if now - told.get(tid, -1e9) > GAME_DAY and npc.age >= 10:
        told[tid] = now
        m.remember(now, "scandal", "I saw %s %s" % (name, "wandering about practically naked" if ex > 0.6 else "out in public half-dressed"),
                   tid, [round(v) for v in s.get("pos", [0, 0, 0])], -0.2 if prude > 0.5 else 0.1, 0.55 + 0.3 * k,
                   tags=["scandal", "gossip", "exposed"])


def appraise_sight(npc, seen, now):
    """React emotionally to what is in view.  seen: list of percept dicts."""
    m = npc.mind
    for s in seen:
        k = s["kind"]
        if k == "weapon_aimed":
            m.feel("fear", 0.4 + 0.3 * (1 - npc.stats.get("courage", 0.5)), s.get("id"), "%s is pointing a weapon at me" % s.get("name", "someone"),
                   None, now)
            m.feel("anger", 0.15 * npc.tags.get("aggressive", 0.2), s.get("id"), "being threatened", None, now)
        elif k == "corpse":
            # the shock comes once (per body, per while); seeing it again is sad, not terrifying
            seen_dead = m.__dict__.setdefault("seen_dead", {})
            first = now - seen_dead.get(s.get("id"), -1e9) > 1800
            seen_dead[s.get("id")] = now
            if first:
                m.feel("fear", 0.3 * (1.2 - npc.stats.get("courage", 0.5)), None, "I saw a body", s.get("pos"), now)
                m.feel("disgust", 0.25, s.get("id"), "the sight of death", None, now)
                m.feel("sadness", 0.2, s.get("id"), "someone died here", None, now)
                if s.get("kin") or s.get("loved"):
                    m.feel("grief", 0.9, s.get("id"), "%s is dead" % s.get("name"), None, now)
        elif k == "person":
            r = m.rel.get(s["id"])
            if r:
                if r["like"] < -0.35:
                    m.feel("anger" if npc.tags.get("aggressive", 0) > 0.4 else "sadness", 0.02 + 0.04 * -r["like"], s["id"],
                           "%s is here and I can't stand them" % s.get("name"), None, now)
                elif "love" in r["tags"]:
                    m.feel("affection", 0.03, s["id"], "seeing %s" % s.get("name"), None, now)
                    m.feel("joy", 0.02, s["id"], "%s is near" % s.get("name"), None, now)
                elif r["like"] > 0.4:
                    m.feel("joy", 0.015, s["id"], "a friend is nearby", None, now)
                if r.get("fear", 0) > 0.4:
                    m.feel("fear", 0.05, s["id"], "%s frightens me" % s.get("name"), None, now)
            ex = s.get("immodest", 0)
            if ex > 0.3:
                appraise_exposed(npc, s, ex, now)
            if s.get("armed") and s.get("hostile_rep"):
                m.feel("fear", 0.08, s["id"], "%s is armed and has a bad name" % s.get("name"), None, now)
        elif k == "fire":
            m.feel("fear", 0.25, None, "fire!", None, now)
        elif k == "creature":
            # a dangerous animal in view (a rad hound in the street, a raider): fear that rises toward what its nearness
            # calls for, as long as it is there - a rat (shooed off) or a wolf pack minding its own hunt is no such thing
            d = s.get("dist", 99.0)
            if s.get("hostile") and not s.get("vermin") and d < 24.0:
                level = (0.25 + 0.45 * (1.0 - d / 24.0)) * (1.2 - npc.stats.get("courage", 0.5))
                m.approach("fear", level, 0.3, s.get("id"), "a %s is prowling about" % str(s.get("species") or "beast").replace("_", " "),
                           None, now)
        elif k == "beauty":
            m.feel("contentment", 0.01 * s.get("v", 0.5), None, "a lovely place", None, now)
