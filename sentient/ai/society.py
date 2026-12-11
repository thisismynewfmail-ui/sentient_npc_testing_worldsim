"""Society: how people live among each other.

* the company meter - a social battery that company drains (fast for loners, slowly for social butterflies)
  and solitude recharges, and a loneliness clock that runs while nobody is around. Too much company makes
  people bored of it and they go off for some space; too long alone and they go looking for people - the loud
  ones call out - and grow sad;
* personal space - standing bodies never overlap; people talking stand close but apart;
* learning the town - every few seconds a person notes the landmarks around them (wells, shops by what they
  sell, fires, guards, the tavern), where the people they know were last seen and where danger was; every
  finished errand strengthens (or, if it failed, weakens) what they know about that place;
* experiences into intentions - a crime seen becomes an intention to report it to a guard, big news an
  intention to tell someone;
* conversations that carry it all - news and gossip pass from person to person as memories marked with who
  told them (and how far they are believed), reports reach guards, and goods change hands.

Everything here works through the NPC manager (`mgr`, the same context object actions and the brain use) and
the Mind's memory structures (life/memory.py). Nothing is scripted: a guard learns of a crime only by seeing
it, by being told in person, or by a call on a telephone someone actually carries.
"""
import math
import random
import re

from ..items import items as I
from ..items import clothing as C
from ..life.memory import GAME_HOUR, GAME_DAY

PERSONAL = 0.78      # metres between two standing people's centres (bodies are 0.6 wide)
TALKING = 1.0        # people in conversation keep about this far apart


# ------------------------------------------------------------------ persona
def sociability(n):
    """How much company someone enjoys before it wears on them: ~0.1 (a loner) .. 1.0 (a social butterfly)."""
    t = n.tags
    s = 0.45 + t.get("outgoing", 0) * 0.45 - t.get("shy", 0) * 0.3 - t.get("loner", 0) * 0.45 - t.get("anxious", 0) * 0.12 \
        + t.get("community", 0) * 0.1 - t.get("gothic", 0) * 0.15
    return max(0.08, min(1.0, s))


def lonely_after(n):
    """Clock seconds alone before company is missed: a few game hours for the sociable, a day or more for loners."""
    return GAME_HOUR * (3.0 + (1.0 - sociability(n)) * 30.0)


def loudness(n):
    """How readily someone calls out for company when nobody is around."""
    t = n.tags
    return max(0.0, min(1.0, 0.2 + t.get("outgoing", 0) * 0.5 + t.get("impulsive", 0) * 0.3 + t.get("anxious", 0) * 0.2
                        - t.get("shy", 0) * 0.5 - t.get("loner", 0) * 0.4))


def crowded(n):
    """0..1: how much this person wants to get away from people right now."""
    return max(0.0, min(1.0, (0.45 - n.mind.company) * 2.2))


def lonely(n):
    """0..1: how much this person misses company right now."""
    return max(0.0, min(1.0, (n.mind.alone_t / lonely_after(n) - 0.8) * 0.8))


# ------------------------------------------------------------------ company meter
def update_company(mgr, n, dt_clock):
    """Called with each perception pass (dt_clock = clock seconds since the last one)."""
    m = n.mind
    near = 0.0
    for pc in n.percepts:
        if pc["kind"] == "person" and pc["dist"] < 7.0:
            r = m.rel.get(pc["id"])
            near += 0.55 if r and (r.get("like", 0) > 0.4 or r.get("kin")) else 1.0
    talking = n.id in mgr.convos or any(c.get("with") == n.id for c in mgr.convos.values()) or mgr.engaged.get(n.id, 0) > mgr.now()
    if talking:
        near = max(near, 1.0)
    s = sociability(n)
    h = dt_clock / GAME_HOUR
    if near > 0.25:
        # company wears on the battery: loners and strangers in a crowd drain it fastest; customers at work
        # and people in your own home much less
        drain = (0.035 + 0.06 * min(4.0, near)) * (1.25 - s) ** 1.6 * h
        br = mgr.brains.get(n.id)
        if br and br.current is not None and br.current.group in ("work", "sleep"):
            drain *= 0.4
        if mgr.privacy_of(n) == "home":
            drain *= 0.6
        m.company = max(0.0, m.company - drain)
        m.alone_t = max(0.0, m.alone_t - dt_clock * 6.0)
    else:
        m.company = min(1.0, m.company + (0.1 + (1.0 - s) * 0.2) * h)
        if not n.sleeping:
            m.alone_t += dt_clock
    n.near_people = near
    # feelings, now and then (not every pass)
    n.soc_t = getattr(n, "soc_t", 0.0) + dt_clock
    if n.soc_t < 8.0:
        return
    n.soc_t = 0.0
    now = mgr.now()
    cr, lo = crowded(n), lonely(n)
    if cr > 0.2 and near > 0.25:
        m.feel("boredom", 0.04 * cr, None, "too many people around", None, now)
        if n.tags.get("anxious", 0) > 0.3:
            m.feel("anxiety", 0.03 * cr, None, "all these people", None, now)
    if lo > 0.2:
        m.feel("loneliness", 0.05 * lo, None, "I haven't seen anyone in ages", None, now)
        m.needs["social"] = max(0.0, m.needs["social"] - 0.02 * lo)
        if lo > 0.75:
            m.feel("sadness", 0.04 * lo, None, "nobody's around", None, now)


# ------------------------------------------------------------------ personal space
def separate(mgr, dt):
    """Push standing people apart so bodies never overlap (sitting and lying people are obstacles, not moved)."""
    from . import nav
    people = [n for n in mgr.active.values() if n.alive and n.state != "dead"]
    grid = {}
    for n in people:
        grid.setdefault((int(n.pos[0] // 2), int(n.pos[2] // 2)), []).append(n)
    p = mgr.s.player
    world = mgr.s.world
    for n in people:
        if n.sitting or n.sleeping or n.body.unconscious or getattr(n.body, "collapsed", False):
            continue
        if n.d.get("display"):
            continue                              # held in a Display Stand's field: the field holds them (sim/display.py)
        if getattr(n, "clinging", False) or (not n.on_ground and nav.holding_on(world, n.pos)):
            continue                              # holding on up a ladder or scaffolding: nobody is shoved off it
        gx, gz = int(n.pos[0] // 2), int(n.pos[2] // 2)
        px = pz = 0.0
        partner = (mgr.convos.get(n.id) or {}).get("with")
        # people on their way somewhere mostly keep going; people standing about step aside for them
        yield_ = 0.3 if abs(n.vel[0]) + abs(n.vel[2]) > 0.3 else 1.0
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for o in grid.get((gx + dx, gz + dz), ()):
                    if o is n or abs(o.pos[1] - n.pos[1]) > 1.3:
                        continue
                    if yield_ < 1.0 and abs(o.vel[0]) + abs(o.vel[2]) > 0.3:
                        continue                  # two people on the move squeeze past (stairs, doorways, lanes)
                    want = TALKING if (o.id == partner or (mgr.convos.get(o.id) or {}).get("with") == n.id) else PERSONAL
                    ddx, ddz = n.pos[0] - o.pos[0], n.pos[2] - o.pos[2]
                    d = math.hypot(ddx, ddz)
                    if d >= want:
                        continue
                    if d < 1e-3:
                        a = (hash(n.id) % 628) / 100.0
                        ddx, ddz, d = math.cos(a), math.sin(a), 1.0
                    f = (want - d) / want
                    w = 1.0 if (o.sitting or o.sleeping) else 0.6 * yield_
                    px += ddx / d * f * w
                    pz += ddz / d * f * w
        # and the player's body
        if p.body.alive and abs(p.pos[1] - n.pos[1]) < 1.6:
            ddx, ddz = n.pos[0] - p.pos[0], n.pos[2] - p.pos[2]
            d = math.hypot(ddx, ddz)
            want = TALKING if mgr.engaged.get(n.id, 0) > mgr.now() else PERSONAL
            if 1e-3 < d < want:
                f = (want - d) / want
                px += ddx / d * f
                pz += ddz / d * f
        if px or pz:
            mag = math.hypot(px, pz)
            sp = min(1.6, 0.6 + mag * 2.0)          # m/s: a gentle side-step, quicker when really squeezed
            vel = [px / mag * sp, 0.0, pz / mag * sp]
            np_, nv, og, hit = nav.move_entity(world, n.pos, vel, dt)
            if og or not n.on_ground:
                n.pos = [np_[0], np_[1], np_[2]]


# ------------------------------------------------------------------ learning the town
VENDOR_KINDS = {
    "food": ("bakery", "greengrocer", "butchery", "eatery", "general_store", "market_hall", "fish_market", "creamery", "tavern"),
    "drink": ("tavern", "brewery", "eatery"),
    "clothes": ("clothier", "boutique", "pawnshop"),
}


def landmarks(mgr, tid):
    """Things worth knowing in a town: [(kind, anchor, building key)], cached until its buildings change."""
    lst = mgr.s.townreg.buildings.get(tid, [])
    sig = (len(lst), sum(1 for e in lst if e.get("status") == "built"))
    cache = mgr.__dict__.setdefault("_landmarks", {})
    hit = cache.get(tid)
    if hit and hit[0] == sig:
        return hit[1]
    out = []
    for e in lst:
        if e.get("status") != "built":
            continue
        store = e.get("store") or ("market_hall" if e.get("kind") in ("market_hall", "plaza") else None)
        kinds = [k for k, v in VENDOR_KINDS.items() if store in v]
        for a in e.get("anchors", []):
            k = a["k"]
            if k == "water_source":
                out.append(("water", a, e["key"]))
            elif k in ("counter", "station") and (a.get("c") or a.get("s")) and store:
                for kk in kinds:
                    out.append((kk, a, e["key"]))
                out.append(("shop:" + store, a, e["key"]))
            elif k in ("hearth", "stove") and e.get("kind") in ("tavern", "inn", "temple", "guardhouse"):
                out.append(("warm", a, e["key"]))
            elif k == "keg":
                out.append(("drink", a, e["key"]))
        if e.get("kind") in ("guardhouse", "barracks"):
            door = next((a for a in e.get("anchors", []) if a["k"] == "door" and a.get("o")), None)
            if door:
                out.append(("guard", dict(door, s=door["o"]), e["key"]))
        if e.get("kind") == "tavern" or store == "tavern":
            seat = next((a for a in e.get("anchors", []) if a["k"] == "seat"), None)
            if seat:
                out.append(("company", seat, e["key"]))
    # the town's wells stand in the street (plan features, not buildings): everyone knows where to draw water - in towns
    # of generation 2 (a version-1 hamlet has a well too, but its people never drew from it: old worlds stay as they were)
    from ..build.city_engine import plan_town, town_gen
    t = mgr.s.town_by_id.get(tid) if hasattr(mgr.s, "town_by_id") else None
    if t is not None and not t.get("destroyed") and town_gen(t) >= 2:
        try:
            plan = plan_town(t, mgr.s.seed)
            y = plan["y"]
            for f in plan.get("features", []):
                if f.get("type") in ("well", "fountain"):
                    x, z = f["x"], f["z"]
                    side = next(((x + dx, z + dz) for dx, dz in ((0, 1), (0, -1), (1, 0), (-1, 0)) if (x + dx, z + dz) in plan["streets"]),
                                (x, z + 1))          # stand on the street beside it
                    out.append(("water", {"k": "water_source", "p": [x, y + 1, z], "s": [side[0], y + 1, side[1]]}, None))
        except Exception:
            pass
    cache[tid] = (sig, out)
    return out


def observe(mgr, n, now):
    """Every few seconds: note the landmarks in view, where known people are, and any danger."""
    m = n.mind
    for pc in n.percepts:
        k = pc["kind"]
        if k == "person":
            r = m.rel.get(pc["id"])
            o = mgr.active.get(pc["id"])
            if r is None and o is not None and o.profession in ("guard", "soldier"):
                r = m.rel_of(pc["id"])            # everyone keeps an eye on where the guards are
            if r is not None:
                r["seen"] = [round(pc["pos"][0], 1), round(pc["pos"][1], 1), round(pc["pos"][2], 1), round(now, 1)]
            if pc.get("player") and r is not None and not r.get("outfit_seen"):
                impression_of_player(mgr, n, r, now)
        elif k == "creature" and pc.get("hostile") and pc["dist"] < 30 and hasattr(mgr, "raise_alarm"):
            mgr.raise_alarm(n, pc, now)                   # "Rad hounds! Get inside!" (heard by everyone about)
        if k == "creature" and pc.get("hostile") and pc["dist"] < 20:
            e = mgr.s.townreg.building_at(pc["pos"][0], pc["pos"][2])
            place = e["key"] if e else n.town
            m.places.learn("danger", pc["pos"], now, town=n.town)
            m.remember(now, "danger", "I saw a %s prowling about" % str(pc.get("species") or "beast").replace("_", " "), pc["id"],
                       [round(v) for v in pc["pos"]], -0.5, 0.55, tags=["danger", str(pc.get("species"))], place=place)
    t = n.town
    if not t:
        return
    known_towns = n.d.setdefault("knows_towns", [])
    marks = landmarks(mgr, t)
    if t not in known_towns:
        # people know their own town: every landmark, quietly, at the start
        known_towns.append(t)
        for kind, a, bkey in marks:
            m.places.learn(kind, a["p"], now, stand=a.get("s") or a.get("c"), building=bkey, town=t, info={"k": a["k"]} if a.get("k") else None)
        return
    for kind, a, bkey in marks:
        p = a["p"]
        if abs(p[1] - n.pos[1]) > 6 or abs(p[0] - n.pos[0]) > 14 or abs(p[2] - n.pos[2]) > 14:
            continue
        if math.dist(p, n.pos) <= 14:
            first = m.places.places.get(m.places.key(kind, p)) is None
            m.places.learn(kind, p, now, stand=a.get("s") or a.get("c"), building=bkey, town=t,
                           info={"k": a["k"]} if a.get("k") else None)
            if first and kind.startswith("shop:") and n.age >= 10:
                st = kind[5:].replace("_", " ")
                mem = m.remember(now, "discovered", "there's a new %s in town" % st, None, list(p), 0.3, 0.4, tags=["shop", kind[5:]],
                                 place=bkey)
                if n.tags.get("curious", 0) + n.tags.get("spendthrift", 0) > 0.4:
                    m.intents.add("visit", 0.25 + n.tags.get("curious", 0) * 0.3, now, target=bkey, about=mem["id"],
                                  data={"kind": kind, "p": list(p), "s": a.get("s") or a.get("c")}, ttl=GAME_DAY)


def impression_of_player(mgr, n, r, now):
    """First look at the player: what they wear says something to people (and is remembered)."""
    p = mgr.s.player
    r["outfit_seen"] = True
    names = []
    style = {}
    for slot, inst in (p.outfit or {}).items():
        t = C.template_of(inst)
        if not t:
            continue
        if slot in ("outer_top", "jacket", "dress", "outer_bottom", "hat", "coat"):
            names.append(inst.get("name") or t.get("name", slot))
        for tag in t.get("tags", []):
            style[tag] = style.get(tag, 0) + 1
    if not names:
        names = ["very little"] if p.modesty() > 0.3 else ["plain clothes"]
    liked = 0.0
    for tag, k in style.items():
        liked += n.tags.get(tag, 0) * 0.04 * k          # people like those who dress like they do
    if style.get("menacing") or style.get("military"):
        liked -= n.tags.get("gentle", 0) * 0.05
    r["like"] = max(-1.0, min(1.0, r.get("like", 0) + liked))
    desc = ", ".join(names[:3]).lower()
    n.mind.remember(now, "met", "a stranger called %s, dressed in %s" % (p.name, desc), p.id, None, 0.1 + liked, 0.35,
                    tags=["player", "appearance"] + sorted(style)[:4])


def outfit_words(outfit):
    names = []
    for slot in ("dress", "outer_top", "jacket", "coat", "outer_bottom", "hat", "feet_outer"):
        inst = (outfit or {}).get(slot)
        if inst:
            names.append(str(inst.get("name") or slot).lower())
    return ", ".join(names) if names else "nothing much"


# ------------------------------------------------------------------ outcomes of errands
ACT_PLACE = {"drink": "water", "fetch_food": "pantry", "sleep": "bed", "warm_up": "warm", "work": "work", "sit": "seat"}


def on_action_end(mgr, n, act, ok):
    """An errand finished (ok) or failed: strengthen or weaken what this person knows about that place."""
    a = getattr(act, "a", None) or act.kw.get("anchor")
    if not a or not a.get("p"):
        return
    now = mgr.now()
    kind = ACT_PLACE.get(act.name)
    if act.name == "buy":
        want = act.kw.get("want") or "goods"
        kind = want if want in VENDOR_KINDS else "shop"
    if act.name == "drink" and a.get("k") == "keg":
        kind = "drink"
    if not kind:
        return
    bkey = act.kw.get("building") or a.get("src")
    n.mind.places.learn(kind, a["p"], now, stand=a.get("s") or a.get("c"), building=bkey, town=n.town, ok=bool(ok),
                        info={"k": a.get("k"), "natural": True} if a.get("natural") else ({"k": a.get("k")} if a.get("k") else None))
    if act.name == "buy":
        e = next((x for x in mgr.s.townreg.buildings.get(n.town, []) if x["key"] == bkey), None)
        store = (e or {}).get("store") or "shop"
        if ok:
            n.mind.remember(now, "trade", "bought some %s at the %s" % (act.kw.get("want") or "things", store.replace("_", " ")), None,
                            list(a["p"]), 0.15, 0.2, tags=["shop", store, str(act.kw.get("want"))], place=bkey)
        else:
            n.mind.remember(now, "trade", "the %s had nothing for me" % store.replace("_", " "), None, list(a["p"]), -0.25, 0.3,
                            tags=["shop", store, "disappointed"], place=bkey)


def known_place(mgr, n, kind, min_w=0.22):
    """An anchor for the best place this person knows of that kind (or None)."""
    r = n.mind.places.best(kind, n.pos, mgr.now(), town=n.town, min_w=min_w)
    if r is None:
        return None
    info = r.get("info") or {}
    return {"k": info.get("k") or kind, "p": list(r["p"]), "s": r.get("s"), "src": r.get("b"), "natural": info.get("natural", False),
            "known": True}


# ------------------------------------------------------------------ crimes and reports
def witnessed(mgr, n, crime, culprit, victim, pos, now):
    """Someone saw a crime with their own eyes: a memory, feelings, and maybe an intention to report it."""
    e = mgr.s.townreg.building_at(pos[0], pos[2])
    place = e["key"] if e else n.town
    mem = n.mind.remember(now, "witness", "I saw %s commit %s%s" % (mgr.name_of(culprit), crime,
                                                                    (" against " + mgr.name_of(victim)) if victim else ""),
                          culprit, [round(v) for v in pos], -0.6, 0.75, tags=["crime", crime], about=victim, place=place)
    if n.profession in ("guard", "soldier"):
        return mem
    t = n.tags
    duty = t.get("lawful", 0) + t.get("community", 0) * 0.6 + t.get("kind", 0) * 0.3 + n.stats.get("courage", 0.5) * 0.3 \
        - t.get("greedy", 0) * 0.2 - t.get("rebellious", 0) * 0.3 - max(0.0, n.mind.rel_of(culprit).get("like", 0)) * 0.6
    if victim and n.mind.rel.get(victim, {}).get("like", 0) > 0.3:
        duty += 0.3
    if duty > 0.2:
        n.mind.intents.add("report", min(1.3, 0.45 + duty), now, target=culprit, about=mem["id"],
                           data={"crime": crime, "pos": [round(v) for v in pos], "victim": victim}, ttl=GAME_DAY)
    return mem


def nearest_guard(mgr, n, max_age=GAME_DAY):
    """A guard to report to: one in sight, else where a guard was last seen, else the guardhouse."""
    best = None
    for pc in n.percepts:
        if pc["kind"] == "person":
            o = mgr.active.get(pc["id"])
            if o is not None and o.alive and o.profession in ("guard", "soldier") and o is not n and not o.d.get("display"):
                if best is None or pc["dist"] < best[0]:
                    best = (pc["dist"], ("guard", o.id))
    if best:
        return best[1]
    now = mgr.now()
    for oid, r in n.mind.rel.items():
        o = mgr.active.get(oid)
        if o is None or not o.alive or o.profession not in ("guard", "soldier") or not r.get("seen") or o.d.get("display"):
            continue                                   # (a guard held in a Display Stand's field takes no reports)
        if now - r["seen"][3] < max_age:
            d = math.dist(r["seen"][:3], n.pos)
            if best is None or d < best[0]:
                best = (d, ("guard", o.id))
    if best:
        return best[1]
    gh = known_place(mgr, n, "guard", min_w=0.1)
    if gh:
        return ("place", gh)
    return None


def any_guard(mgr, n):
    """For a telephone call: the nearest guard on duty anywhere in town."""
    best = None
    for o in mgr.active.values():
        if o.alive and o.profession in ("guard", "soldier") and o.town == n.town and o is not n and not o.d.get("display"):
            d = math.dist(o.pos, n.pos)
            if best is None or d < best[0]:
                best = (d, o)
    return best[1] if best else None


def has_phone(n):
    return any(it and it.get("k") == "smartphone" for it in n.inv.slots)


def deliver_report(mgr, reporter, guard, it, now, by_phone=False):
    """A guard hears a report in person or on the telephone, believes it according to trust, and acts."""
    data = it.get("data") or {}
    culprit = it.get("target")
    mem = reporter.mind.mem.get(it.get("about")) if it.get("about") else None
    text = (mem or {}).get("text") or "%s committed %s" % (mgr.name_of(culprit), data.get("crime", "a crime"))
    trust = max(0.2, guard.mind.rel_of(reporter.id).get("trust", 0.3) + 0.3)
    guard.mind.remember(now, "report", "%s told me: %s" % (reporter.d["first"], text), culprit, data.get("pos"), -0.5, 0.8,
                        tags=["crime", "report", data.get("crime", "crime")], about=reporter.id, src="told:" + reporter.id,
                        conf=min(1.0, trust))
    guard.mind.intents.add("pursue", min(1.4, 0.6 + trust * 0.6), now, target=culprit, about=it.get("about"),
                           data={"crime": data.get("crime"), "pos": data.get("pos"), "by": reporter.id}, ttl=GAME_DAY)
    if mem is not None:
        mem.setdefault("told", []).append(guard.id)
    reporter.mind.intents.drop(it)
    reporter.mind.feel("contentment", 0.1, guard.id, "I told the guard", None, now)
    if culprit == mgr.s.player.id:
        fine = {"theft": 25.0, "assault": 60.0, "murder": 400.0, "kidnapping": 150.0, "public indecency": 10.0}.get(data.get("crime"), 30.0)
        mgr.s.player.bounty = round(getattr(mgr.s.player, "bounty", 0.0) + fine * trust, 1)
        mgr.s.notify("law", "A guard has heard about your %s%s." % (data.get("crime", "crime"), " over the telephone" if by_phone else ""))
    mgr.say(guard, random.choice(["I'll look into it.", "Thank you. Leave it with me.", "Right. Where did they go?",
                                  "Understood - I'm on it."]))


# ------------------------------------------------------------------ news, gossip and trade in conversation
def topic_weights(mgr, a, b):
    """Extra conversation topics drawn from memory and intentions: {topic: weight}."""
    now = mgr.now()
    out = {}
    if b.profession in ("guard", "soldier") and a.mind.intents.top("report"):
        out["report"] = 6.0
    news = a.mind.mem.tellable(now, b.id, k=3)
    if news:
        rb = b.mind.rel_of(a.id)
        out["share"] = (0.6 + a.tags.get("outgoing", 0) * 0.6 + (0.4 if a.mind.intents.top("tell") else 0)) * \
            (0.6 + max(0.0, rb.get("like", 0)) * 0.6) * min(1.5, sum(abs(m.get("v", 0)) + m.get("imp", 0) for m in news))
    want = trade_want(a)
    if want and trade_offer(b, want):
        out["trade"] = 1.2
    return out


def share_line(mgr, a, b):
    m = (a.mind.mem.tellable(mgr.now(), b.id, k=1) or [None])[0]
    if m is None:
        return None, "Nothing much has happened, really."
    text = m["text"]
    if m.get("src", "self").startswith("told:"):
        line = random.choice(["Did you hear? %s.", "Word is, %s.", "Someone told me %s."]) % core_of(m, a.d["first"])
    else:
        line = random.choice(["You won't believe this - %s!", "Guess what? %s.", "I have to tell someone: %s."]) % text
    line = re.sub(r"\ba ([aeiouAEIOU])", r"an \1", line)
    return m, line[0].upper() + line[1:]


def third_party_news(mgr, a, b):
    """Real gossip: something a remembers about somebody else (never made up)."""
    for m in a.mind.mem.tellable(mgr.now(), b.id, k=8):
        who = m.get("who") or m.get("about")
        if who and who not in (a.id, b.id):
            return m
    return None


def _retell(text, teller):
    """First-person memory text as someone else would pass it on: 'X insulted me' -> 'X insulted Ana'."""
    t = re.sub(r"\bI'm\b", teller + " is", text)
    t = re.sub(r"\bI've\b", teller + " has", t)
    t = re.sub(r"\bI\b", teller, t)
    t = re.sub(r"\bme\b", teller, t)
    t = re.sub(r"\bmy\b", teller + "'s", t)
    t = re.sub(r"\bmyself\b", teller, t)
    return t


def core_of(m, owner_name):
    """What a memory says, told from outside (no nested 'X told me Y told me ...')."""
    return m.get("core") or _retell(m.get("text", ""), owner_name)


def _third(text):
    t = text
    for a, b in (("I saw ", "someone saw "), ("I ", "they ")):
        if t.startswith(a):
            t = b + t[len(a):]
            break
    return t[0].lower() + t[1:] if t else t


def apply_share(mgr, a, b, m, now):
    """b hears a's news: maybe interested, maybe believes it; it becomes b's memory (marked as told), shifts how
    b feels about the people in it, and can travel on from b."""
    if m is None:
        return None
    m.setdefault("told", []).append(b.id)
    rb = b.mind.rel_of(a.id)
    interest = 0.35 + rb.get("like", 0) * 0.35 + b.tags.get("curious", 0) * 0.2 + b.tags.get("outgoing", 0) * 0.15
    for tg in m.get("tags", []):
        if b.tags.get(tg, 0) > 0.3 or tg in (b.d.get("interests") or {}):
            interest += 0.15
    knows = [x for x in (m.get("who"), m.get("about")) if x and x in b.mind.rel]
    interest += 0.2 * len(knows)
    if interest < 0.4:
        return random.choice(["Hm.", "If you say so.", "Is that so."])
    conf = max(0.1, min(1.0, m.get("conf", 1.0) * (0.45 + rb.get("trust", 0.3) * 0.7)))
    core = core_of(m, a.d["first"])
    told = b.mind.remember(now, m["kind"], "%s told me that %s" % (a.d["first"], core), m.get("who"), m.get("where"),
                           m.get("v", 0) * 0.7, max(0.15, m.get("imp", 0.3) * 0.7), tags=m.get("tags", []), about=m.get("about"),
                           place=m.get("place"), src="told:" + a.id, conf=conf)
    told["core"] = core
    culprit = m.get("who")
    if culprit and culprit not in (a.id, b.id):
        b.mind.adjust(culprit, like=(0.06 if m.get("v", 0) > 0 else -0.06) * conf)
    if "crime" in m.get("tags", []):
        if b.profession in ("guard", "soldier"):
            b.mind.intents.add("pursue", 0.4 + conf * 0.5, now, target=culprit, about=told["id"],
                               data={"crime": (m.get("tags") or ["", "crime"])[1] if len(m.get("tags", [])) > 1 else "crime",
                                     "pos": m.get("where"), "by": a.id}, ttl=GAME_DAY)
        if culprit == mgr.s.player.id:
            tw = mgr.s.townreg.town_at(b.pos[0], b.pos[2])
            mgr.s.player.add_rep([tw["id"] if tw else None], -1.0 * conf, None)
    if "shop" in m.get("tags", []) and m.get("where"):
        b.mind.places.learn("shop:" + (m["tags"][1] if len(m["tags"]) > 1 else "shop"), m["where"], now, building=m.get("place"),
                            town=b.town, src="told")
    if m.get("v", 0) < -0.4:
        b.mind.feel("surprise", 0.15, a.id, "what %s told me" % a.d["first"], None, now)
        return random.choice(["No! Really?", "That's terrible.", "I can't believe it.", "Oh no..."])
    if m.get("v", 0) > 0.4:
        b.mind.feel("joy", 0.08, a.id, "good news from %s" % a.d["first"], None, now)
        return random.choice(["That's wonderful!", "How lovely!", "Good for them!"])
    return random.choice(["Huh, interesting.", "I didn't know that.", "Fancy that."])


def trade_want(n):
    """What this person would buy from someone else right now: 'food', 'drink' or None."""
    b = n.body
    has_food = any(it and (I.get(it["k"]) or {}).get("food") and "drink" not in (I.get(it["k"]) or {}).get("tags", []) for it in n.inv.slots)
    has_drink = any(it and "drink" in (I.get(it["k"]) or {}).get("tags", []) for it in n.inv.slots)
    if b.thirst > 0.45 and not has_drink and n.wallet > 2:
        return "drink"
    if b.hunger > 0.5 and not has_food and n.wallet > 2:
        return "food"
    return None


def trade_offer(n, want):
    """Index of an item n can spare (they keep at least one for themselves)."""
    found = []
    for i, it in enumerate(n.inv.slots):
        if not it or it.get("fav"):
            continue
        d = I.get(it["k"]) or {}
        f = d.get("food")
        if not f:
            continue
        is_drink = "drink" in d.get("tags", [])
        if (want == "drink") == is_drink and not f.get("alcohol"):
            found.append((i, it))
    total = sum(it["n"] for _, it in found)
    return found[0][0] if found and total >= 2 else None


def do_trade(mgr, a, b, now):
    """a buys something to eat or drink from b, if b is willing - real goods for real money."""
    want = trade_want(a)
    i = trade_offer(b, want) if want else None
    if i is None:
        return "Sorry, I've nothing to spare."
    it = b.inv.slots[i]
    price = round(max(1.0, mgr.s.economy.price(b.town, it) if hasattr(mgr.s.economy, "price") else (I.get(it["k"]) or {}).get("value", 2)), 1)
    rb = b.mind.rel_of(a.id)
    if rb.get("like", 0) < -0.25 or (b.tags.get("greedy", 0) > 0.6 and a.wallet < price * 1.5):
        return "No, I'd rather not."
    if b.tags.get("generous", 0) > 0.5 and rb.get("like", 0) > 0.35:
        price = 0.0                                  # a friend gives it for nothing
    part = b.inv.take_slot(i, 1)
    if a.inv.add(part) is not None:
        b.inv.add(part)
        return "Your pockets are full!"
    a.wallet = round(a.wallet - price, 2)
    b.wallet = round(b.wallet + price, 2)
    name = I.name_of(part).lower()
    a.mind.remember(now, "trade", "%s %s me a %s" % (b.d["first"], "gave" if price == 0 else "sold", name), b.id, None,
                    0.3 if price == 0 else 0.1, 0.3, tags=["trade", want] + (["gift"] if price == 0 else []))
    b.mind.remember(now, "trade", "%s %s a %s" % ("gave" if price == 0 else "sold", a.d["first"], name), a.id, None,
                    0.1, 0.2, tags=["trade", want])
    if price == 0:
        a.mind.adjust(b.id, like=0.06, trust=0.04)
        a.mind.feel("gratitude", 0.2, b.id, "%s gave me a %s" % (b.d["first"], name), None, now)
        return "Here - have it, no charge."
    return "That'll be %s. Here you go." % (("%.0f" % price) + " coins")
