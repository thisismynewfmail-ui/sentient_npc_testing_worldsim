"""Per-person memory: what happened (episodes), where things are (a map of places), and what they mean to
do about it (intentions).

Episodic memory - a "sketch" vector store
-----------------------------------------
Every memory is a small structured record::

    {"id", "t", "kind", "text", "who", "about", "where", "place", "tags", "v" (valence -1..1),
     "imp" (importance 0..1), "src" ("self" or "told:<id>"), "conf" (how sure), "s" (strength), "n" (times
     experienced), "rt" (last rehearsed), "told" [people it was passed on to]}

and a sparse vector made by *feature hashing* its tokens - its kind, tags, the people and place involved and
the words of its text - into 512 signed buckets, normalised (a "sketch", ~10-25 non-zero entries). Recall is
an inverted index over people / places / tags / kinds for candidates, then cosine similarity against the
query's sketch, weighted by importance, emotional weight and strength. That gives relevant retrieval with no
external vector database: a few hundred memories per person cost microseconds to search and a few KB to save.

Memories obey a forgetting curve: strength fades with time (slower for important memories and ones lived
through more than once) and is restored when the memory is recalled or the same thing happens again. When the
store is full the weakest, least important memories are forgotten first.

The map of places
-----------------
People learn where things are - wells, pantries, shops by what they sell, their work, warm fires, guards,
places where something bad happened - by using them, passing them and being told. Each place has a weight
that grows with every successful visit and shrinks when a trip fails (shop empty, no way in), so habits form
and fade: people go back to the well that works and stop trying the one that doesn't.

Intentions
----------
Important memories become intentions with a weight - tell a friend the news, report a crime to a guard, visit
the new shop, avoid someone. New events raise or lower those weights; the brain turns the strongest into
actions when nothing more pressing is going on.

All of it serialises to plain JSON inside the person's record (Mind.to_json), and loads older saves that only
had the simple memory list.
"""
import math
import re
import zlib

DIM = 512
STOP = set("""a an the of to in on at for and or but i me my mine we us our you your he him his she her they them their
it its is was were be been being am are with by from that this these those there here so as not no yes do did does
had has have just very really too about into over after before then than when what who whom which while i'm i've
ive im dont don't""".split())
GAME_HOUR = 50.0                 # clock seconds per game hour
GAME_DAY = GAME_HOUR * 24


def _hash(tok):
    return zlib.crc32(tok.encode("utf-8"))


def tokens(kind=None, text="", who=None, about=None, place=None, tags=()):
    """Weighted tokens of a memory or a query."""
    out = []
    if kind:
        out.append(("k:" + kind, 2.0))
    for t in tags or ():
        out.append(("t:" + str(t), 2.0))
    if who:
        out.append(("p:" + str(who), 2.5))
    if about and about != who:
        out.append(("p:" + str(about), 2.0))
    if place:
        out.append(("l:" + str(place), 1.5))
    for w in re.findall(r"[a-z']+", (text or "").lower()):
        if len(w) > 2 and w not in STOP:
            out.append(("w:" + w.strip("'"), 1.0))
    return out


def sketch(toks):
    """Signed feature hashing into DIM buckets, L2-normalised: {bucket: value}."""
    v = {}
    for tok, wgt in toks:
        h = _hash(tok)
        i = h % DIM
        v[i] = v.get(i, 0.0) + (wgt if (h >> 20) & 1 else -wgt)
    n = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {i: x / n for i, x in v.items() if x}


def cosine(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(i, 0.0) for i, x in a.items())


class MemoryStore:
    """Episodic memories over a plain list (the same list object Mind keeps and saves)."""
    CAP = 220

    def __init__(self, items=None):
        self.items = items if items is not None else []
        self.by_id = {}
        self.vec = {}
        self.index = {}
        self.next_id = 1
        for m in self.items:
            self._prep(m)

    # -- internals ---------------------------------------------------------------
    def _prep(self, m):
        if "id" not in m or m["id"] in self.by_id:
            m["id"] = self.next_id
        self.next_id = max(self.next_id, int(m["id"]) + 1)
        m.setdefault("tags", [])
        m.setdefault("s", 1.0)
        m.setdefault("n", 1)
        m.setdefault("src", "self")
        m.setdefault("conf", 1.0)
        m.setdefault("v", 0.0)
        m.setdefault("imp", 0.3)
        self.by_id[m["id"]] = m
        toks = tokens(m.get("kind"), m.get("text", ""), m.get("who"), m.get("about"), m.get("place"), m["tags"])
        self.vec[m["id"]] = sketch(toks)
        for tok, _ in toks:
            if not tok.startswith("w:"):
                self.index.setdefault(tok, set()).add(m["id"])

    def _unindex(self, m):
        self.by_id.pop(m["id"], None)
        self.vec.pop(m["id"], None)
        for tok, _ in tokens(m.get("kind"), "", m.get("who"), m.get("about"), m.get("place"), m.get("tags", ())):
            s = self.index.get(tok)
            if s:
                s.discard(m["id"])
                if not s:
                    self.index.pop(tok, None)

    def strength(self, m, now):
        """Forgetting curve: fades over game days; important and repeated memories last much longer."""
        age = max(0.0, now - m.get("rt", m.get("t", 0.0)))
        tau = GAME_DAY * (0.6 + m.get("imp", 0.3) * 5.0) * (1.0 + 0.6 * min(6, m.get("n", 1) - 1))
        return m.get("s", 1.0) * math.exp(-age / tau)

    def _forget(self, now):
        if len(self.items) <= self.CAP:
            return
        ranked = sorted(self.items, key=lambda m: self.strength(m, now) * (0.2 + m.get("imp", 0.3)) + abs(m.get("v", 0)) * 0.1)
        drop = ranked[:len(self.items) - self.CAP + 20]
        ids = set(id(m) for m in drop)
        for m in drop:
            self._unindex(m)
        self.items[:] = [m for m in self.items if id(m) not in ids]

    # -- API -------------------------------------------------------------------
    def add(self, t, kind, text, who=None, where=None, valence=0.0, importance=0.3, tags=(), about=None, place=None,
            src="self", conf=1.0, merge_window=GAME_HOUR):
        """Store an experience. The same kind of thing with the same people at the same place shortly after an
        earlier one strengthens that memory instead of adding a copy."""
        for m in reversed(self.items[-12:]):
            if m.get("kind") == kind and m.get("who") == who and m.get("about") == about and m.get("place") == place \
                    and t - m.get("t", 0) < merge_window and m.get("text") == text:
                m["n"] = m.get("n", 1) + 1
                m["s"] = min(2.0, self.strength(m, t) + 0.3)
                m["rt"] = round(t, 1)
                m["imp"] = round(min(1.0, max(m.get("imp", 0.3), importance) + 0.03), 2)
                return m
        m = {"t": round(t, 1), "kind": kind, "text": text, "who": who, "where": where, "v": round(valence, 2),
             "imp": round(importance, 2), "tags": list(tags or ()), "about": about, "place": place, "src": src,
             "conf": round(conf, 2), "s": 1.0, "n": 1}
        self.items.append(m)
        self._prep(m)
        self._forget(t)
        return m

    def search(self, text="", who=None, kind=None, tags=(), place=None, k=5, now=0.0, min_score=0.04, rehearse=True,
               exclude_kinds=()):
        """The k most relevant memories for a query (text and/or people, kind, tags, place)."""
        toks = tokens(kind, text, who, None, place, tags)
        q = sketch(toks) if toks else {}
        cand = set()
        for tok, _ in toks:
            if not tok.startswith("w:"):
                cand |= self.index.get(tok, set())
        if text or not cand:
            cand = set(self.by_id)          # free text: everything is a candidate (a few hundred at most)
        scored = []
        for mid in cand:
            m = self.by_id.get(mid)
            if m is None or m.get("kind") in exclude_kinds:
                continue
            sim = cosine(q, self.vec.get(mid, {})) if q else 0.3
            if who and (m.get("who") == who or m.get("about") == who):
                sim += 0.35
            if kind and m.get("kind") == kind:
                sim += 0.2
            if sim <= 0:
                continue
            sc = sim * (0.35 + m.get("imp", 0.3)) * (0.3 + 0.7 * min(1.5, self.strength(m, now))) * (0.7 + 0.3 * abs(m.get("v", 0)))
            scored.append((sc, mid, m))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        out = [m for sc, _, m in scored[:k] if sc >= min_score]
        if rehearse:
            for m in out:
                m["s"] = round(min(2.0, self.strength(m, now) + 0.2), 3)
                m["rt"] = round(now, 1)
        return out

    def recent(self, who=None, kind=None, n=5):
        out = [m for m in reversed(self.items) if (who is None or m.get("who") == who or m.get("about") == who)
               and (kind is None or m.get("kind") == kind)]
        return out[:n]

    def get(self, mid):
        return self.by_id.get(mid)

    def tellable(self, now, listener=None, k=6):
        """Memories worth bringing up in conversation: vivid, fairly recent, not yet told to this listener."""
        out = []
        for m in self.items:
            if m.get("kind") in ("talk", "uncanny", "intimacy", "met") or "private" in (m.get("tags") or ()):
                continue
            if listener is not None and listener in (m.get("told") or ()):
                continue
            if m.get("who") == listener and m.get("kind") not in ("gift", "help", "romance"):
                continue
            st = self.strength(m, now)
            if st < 0.3:
                continue
            news = math.exp(-max(0.0, now - m.get("t", 0)) / (GAME_DAY * 2.0))
            val = (abs(m.get("v", 0)) * 0.6 + m.get("imp", 0.3) * 0.6) * (0.4 + 0.6 * news) * min(1.0, st) * m.get("conf", 1.0)
            if val > 0.12:
                out.append((val, m))
        out.sort(key=lambda x: -x[0])
        return [m for _, m in out[:k]]


class PlaceMap:
    """What a person knows about where things are."""
    CAP = 140

    def __init__(self, data=None):
        self.places = dict(data or {})

    @staticmethod
    def key(kind, p):
        return "%s@%d,%d,%d" % (kind, int(p[0]), int(p[1]), int(p[2]))

    def learn(self, kind, p, now, stand=None, building=None, town=None, ok=None, src="self", info=None):
        k = self.key(kind, p)
        r = self.places.get(k)
        if r is None:
            r = {"k": kind, "p": [int(p[0]), int(p[1]), int(p[2])], "s": list(stand) if stand else None, "b": building,
                 "town": town, "w": 0.2 if src != "self" else 0.35, "ok": 0, "fail": 0, "t": round(now, 1), "src": src}
            if info:
                r["info"] = info
            self.places[k] = r
        r["t"] = round(now, 1)
        if stand and not r.get("s"):
            r["s"] = list(stand)
        if ok is True:
            r["ok"] += 1
            r["w"] = round(min(1.0, self._w(r, now) + 0.15), 3)
            r["src"] = "self"
        elif ok is False:
            r["fail"] += 1
            r["w"] = round(max(0.0, self._w(r, now) - 0.25), 3)
        else:
            r["w"] = round(min(1.0, self._w(r, now) + 0.04), 3)
        if len(self.places) > self.CAP:
            weakest = sorted(self.places.items(), key=lambda kv: self._w(kv[1], now))[:len(self.places) - self.CAP + 10]
            for kk, _ in weakest:
                self.places.pop(kk, None)
        return r

    def _w(self, r, now):
        # unused knowledge fades over about a week of game time
        return r.get("w", 0.3) * math.exp(-max(0.0, now - r.get("t", 0.0)) / (GAME_DAY * 7.0))

    def best(self, kind, pos, now, town=None, min_w=0.12, exclude=()):
        best = None
        for k, r in self.places.items():
            if r["k"] != kind or k in exclude or (town and r.get("town") and r["town"] != town):
                continue
            w = self._w(r, now)
            if w < min_w:
                continue
            d = math.dist(r["p"], pos) if pos else 0.0
            sc = w * (1.0 + r["ok"]) / (1.0 + r["ok"] + r["fail"] * 1.5) / (1.0 + d / 30.0)
            if best is None or sc > best[0]:
                best = (sc, r)
        return best[1] if best else None

    def known(self, kind, now, min_w=0.12):
        return [r for r in self.places.values() if r["k"] == kind and self._w(r, now) >= min_w]


class Intentions:
    """Things a person means to do, each with a weight that new events push up or down."""
    CAP = 12

    def __init__(self, data=None):
        self.items = list(data or [])

    def add(self, kind, weight, now, target=None, about=None, data=None, ttl=GAME_DAY * 2):
        for it in self.items:
            if it["kind"] == kind and it.get("target") == target and it.get("about") == about:
                it["w"] = round(min(1.5, max(it["w"], weight) + 0.05), 3)
                it["exp"] = round(max(it["exp"], now + ttl), 1)
                if data:
                    it.setdefault("data", {}).update(data)
                return it
        it = {"kind": kind, "w": round(weight, 3), "target": target, "about": about, "t": round(now, 1), "exp": round(now + ttl, 1)}
        if data:
            it["data"] = data
        self.items.append(it)
        if len(self.items) > self.CAP:
            self.items.sort(key=lambda x: -x["w"])
            del self.items[self.CAP:]
        return it

    def tick(self, now, dt_hours):
        keep = []
        for it in self.items:
            if it["exp"] < now or it["w"] < 0.03:
                continue
            it["w"] = round(it["w"] * 0.5 ** (dt_hours / 12.0), 4)      # half-life of half a game day
            keep.append(it)
        self.items = keep

    def top(self, kind=None):
        c = [it for it in self.items if kind is None or it["kind"] == kind]
        return max(c, key=lambda x: x["w"]) if c else None

    def of(self, kind):
        return [it for it in self.items if it["kind"] == kind]

    def drop(self, it):
        if it in self.items:
            self.items.remove(it)

    def bump(self, kind, target, delta):
        for it in self.items:
            if it["kind"] == kind and (target is None or it.get("target") == target):
                it["w"] = round(max(0.0, min(1.5, it["w"] + delta)), 3)
