"""This round's NPC behaviour, checked in a running town (no LLM):

  * feelings stay in balance: nobody is consumed by a bad feeling and glowing with a good one at the same
    time, strong shame keeps joy and affection down, and temperament sets how strongly people feel;
  * being watched comes from anyone's eyes - another person looking at someone counts just like the
    player - so someone seen underdressed by a neighbour (with the player far away) feels it and acts;
  * furniture is noticed live: a resident's bed broken -> they stop counting on it (a sleeper wakes up);
    every bed in the house gone -> no bed; a bed put in -> they take it;
  * "Pause meters" holds hunger, thirst and tiredness (they can only get better), adds no feelings and
    no protection, and the meters run again once it is switched off;
  * Save & quit returns promptly with everything on disk.

    python tests/test_npc_awareness.py [seed]
"""
import math
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


class FakeWS:
    def __init__(self):
        self.out = []

    def send_json(self, m):
        self.out.append(m)

    def send_text(self, t):
        pass


def ticks(s, n):
    for _ in range(n):
        s._tick(0.05)


def emotions_check(s):
    """Sample everyone while the town lives its life: no one at the top of a bad and a good feeling at once."""
    from sentient.life.mind import VALENCE
    worst = 0.0
    bad = []
    for n in s.npcs.active.values():
        if not n.alive:
            continue
        neg = max([v for k, v in n.mind.emotions.items() if VALENCE.get(k, 0) <= -0.5] or [0.0])
        pos = max([v for k, v in n.mind.emotions.items() if VALENCE.get(k, 0) >= 0.5] or [0.0])
        over = pos - (1.0 - 0.75 * neg)
        worst = max(worst, over)
        if over > 0.02:
            bad.append((n.name, dict((k, round(v, 2)) for k, v in n.mind.emotions.items() if v > 0.1)))
    return worst, bad


def mind_scenarios():
    from sentient.life.mind import Mind
    temper = {"extraversion": 0.5, "neuroticism": 0.5, "agreeableness": 0.5, "romance": 0.6, "aggression": 0.4, "openness": 0.5}

    def scene(tp, tags, vals, expo, eyes):
        """A loved one close by for 140 s; from 40 s on, being seen underdressed (as npcs._perceive does it)."""
        m = Mind()
        m.set_persona(tp, tags, vals)
        mod = vals["modesty"]
        t = 0.0
        for i in range(400):
            t += 0.35
            m.feel("affection", 0.03, "n2", "seeing Tom", None, t)
            m.feel("joy", 0.02, "n2", "Tom is near", None, t)
            if i > 115:
                m.approach("shame", expo * (0.35 + eyes * 0.9) * (0.7 + mod * 0.6), 0.12, "n2", "Tom can see me", "public", t)
                m.approach("embarrassment", expo * (0.2 + eyes * 1.0) * (0.7 + mod * 0.6), 0.15, "n2", "Tom is looking", "public", t)
            m.decay(0.35)
        return m.emotions

    e = scene(temper, {"shy": 0.3}, {"modesty": 0.6}, 0.48, 0.95)
    check(0.4 < e.get("shame", 0) < 0.85, "seen in underwear, shame settles where the situation puts it (%.2f)" % e.get("shame", 0))
    check(e.get("joy", 0) < 0.15 and e.get("affection", 0) < 0.3,
          "and it keeps joy and affection down while it lasts (joy %.2f, affection %.2f)" % (e.get("joy", 0), e.get("affection", 0)))
    shy = scene(dict(temper, neuroticism=0.75), {"shy": 0.9}, {"modesty": 0.9}, 0.9, 1.0)
    bold = scene(dict(temper, neuroticism=0.2, extraversion=0.8), {"proud": 0.8}, {"modesty": 0.1}, 0.48, 0.95)
    check(shy.get("shame", 0) > 0.85 and shy.get("joy", 0) < 0.08, "a shy, modest person nearly bare in a crowd is mortified (shame %.2f, joy %.2f)"
          % (shy.get("shame", 0), shy.get("joy", 0)))
    check(bold.get("shame", 0) < 0.35 and bold.get("affection", 0) > e.get("affection", 0),
          "a bold, immodest one shrugs much of it off (shame %.2f, affection %.2f)" % (bold.get("shame", 0), bold.get("affection", 0)))
    # a threat does not wear off while it lasts, and loneliness deepens with time alone
    m = Mind()
    m.set_persona(temper, {}, {})
    for i in range(340):
        m.feel("fear", 0.55, "p", "someone is pointing a weapon at me", None, i * 0.35)
        m.decay(0.35)
    check(m.emotions.get("fear", 0) > 0.85, "fear stays high while a weapon stays pointed (%.2f)" % m.emotions.get("fear", 0))
    m = Mind()
    m.set_persona(temper, {}, {})
    for i in range(450):
        m.feel("loneliness", 0.0425, None, "I haven't seen anyone in ages", None, 0)
        m.feel("sadness", 0.034, None, "nobody's around", None, 0)
        m.decay(8.0)
    check(max(m.emotions.get("sadness", 0) * 0.9, m.emotions.get("loneliness", 0) * 0.85) > 0.55,
          "an hour alone is enough to make someone cry (sadness %.2f, loneliness %.2f)" % (m.emotions.get("sadness", 0), m.emotions.get("loneliness", 0)))
    # temperament: a shy, modest person feels the same moment more than a bold, immodest one
    shy, bold = Mind(), Mind()
    shy.set_persona(dict(temper, neuroticism=0.8, extraversion=0.2), {"shy": 0.9}, {"modesty": 0.9})
    bold.set_persona(dict(temper, neuroticism=0.2, extraversion=0.8), {"proud": 0.8}, {"modesty": 0.1})
    for mm in (shy, bold):
        mm.feel("embarrassment", 0.3, None, "tripped in front of everyone", None, 0.0)
    check(shy.emotions["embarrassment"] > bold.emotions["embarrassment"] * 1.5,
          "temperament scales feelings (shy %.2f vs bold %.2f)" % (shy.emotions["embarrassment"], bold.emotions["embarrassment"]))
    # the same thing over and over moves us less each time
    h = Mind()
    h.set_persona(temper, {}, {})
    h.feel("joy", 0.2, None, "a compliment", None, 0.0)
    first = h.emotions["joy"]
    for _ in range(12):
        h.feel("joy", 0.2, None, "a compliment", None, 0.0)
    check(h.emotions["joy"] < 0.85, "repeated praise habituates (joy %.2f after 13, first %.2f)" % (h.emotions["joy"], first))


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.world import blocks as B
    from sentient.sim.session import facing_from_yaw
    from sentient.persist import writer
    mind_scenarios()
    data = tempfile.mkdtemp(prefix="npcaware_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Aware", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        conn = app.connect(FakeWS())
        s._handle(conn, {"t": "join"})
        p = s.player
        p.body.god = True
        street = list(p.pos)                         # the player arrives on a street of the town
        w = s.world
        cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.request(cx + dx, cz + dz)
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.wait_chunk(cx + dx, cz + dz, 30)
        worst = 0.0
        bad = []
        for i in range(24):                        # about an hour of town life
            ticks(s, 100)
            wv, b = emotions_check(s)
            worst = max(worst, wv)
            bad += b
        check(not bad, "no one tops a bad and a good feeling at once (worst overshoot %.3f)%s" % (worst, (": %s" % bad[:2]) if bad else ""))
        mgr = s.npcs
        people = [n for n in mgr.active.values() if n.alive and not n.d.get("party")]
        check(len(people) >= 6, "%d people about" % len(people))

        # ---- watched: a neighbour's eyes, the player far away and looking elsewhere --------------------------
        from sentient.items import clothing as C
        keep = ("inner_top", "inner_bottom", "feet", "feet_outer", "socks")
        adults = [n for n in people if n.age >= 18 and not n.sleeping and not n.body.unconscious
                  and C.modesty_state({k: v for k, v in n.outfit.items() if k in keep}) > 0.25]
        adults.sort(key=lambda n: mgr.privacy_of(n) not in ("outdoors", "public"))
        target = adults[0] if adults else None
        observer = next((o for o in people if o is not target and o.age >= 16 and not o.sleeping and not o.body.unconscious), None)
        if target is None or observer is None:
            check(False, "found someone to undress a little and a neighbour to watch them")
        else:
            if mgr.privacy_of(target) not in ("outdoors", "public"):
                c = nav.nearest_standable(w, int(math.floor(street[0])), int(math.floor(street[1])), int(math.floor(street[2])), 3)
                if c:
                    target.pos = [c[0] + 0.5, c[1], c[2] + 0.5]       # out on the street where the player arrived
            check(mgr.privacy_of(target) in ("outdoors", "public"), "%s is out in public (%s)" % (target.name, mgr.privacy_of(target)))
            fx, fz = -math.sin(target.yaw), -math.cos(target.yaw)
            c = nav.nearest_standable(w, int(math.floor(target.pos[0] + fx * 2.2)), int(math.floor(target.pos[1])), int(math.floor(target.pos[2] + fz * 2.2)), 2)
            if c:
                observer.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            observer.yaw = math.atan2(-(target.pos[0] - observer.pos[0]), -(target.pos[2] - observer.pos[2]))
            target.yaw = math.atan2(-(observer.pos[0] - target.pos[0]), -(observer.pos[2] - target.pos[2]))
            p.pos = [target.pos[0] + 46.0, target.pos[1] + 20.0, target.pos[2] + 46.0]     # far off, up in the air
            p.yaw = math.atan2(-1.0, -1.0) + math.pi                                       # facing away
            for slot in list(target.outfit):
                if slot not in keep:
                    s._handle(conn, {"t": "npc_admin", "id": target.id, "op": "toggle_slot", "slot": slot})
            expo = target.modesty_exposure()
            check(expo > 0.25, "%s is underdressed now (exposure %.2f)" % (target.name, expo))
            sh0 = target.mind.emotions.get("shame", 0.0)
            observer.next_perceive = target.next_perceive = 0.0
            ticks(s, 12)
            by = [oid for oid, _ in target.watched_by]
            check(target.watched > 0.2 and observer.id in by,
                  "being looked at by a neighbour counts: watched %.2f by %s" % (target.watched, [mgr.name_of(x) for x in by]))
            check(p.id not in by, "the player, far away and looking elsewhere, is not one of the watchers")
            ticks(s, 30)
            src = (target.mind.sources.get("shame") or [{}])[-1]
            check(target.mind.emotions.get("shame", 0.0) > sh0 and src.get("src") in by,
                  "%s feels ashamed because %s can see them (%s)" % (target.name, mgr.name_of(src.get("src")), src.get("why")))
            br = mgr.brains.get(target.id)
            reacted = False
            for _ in range(20):
                ticks(s, 10)
                act = br.current.name if br and br.current else None
                if act in ("hide", "change") or target.modesty_exposure() < 0.2:
                    reacted = True
                    break
            check(reacted, "they do something about it (hide, get dressed or cover up): %s" % (br.current.name if br and br.current else None))
            p.pos = [observer.pos[0], observer.pos[1] + 0.1, observer.pos[2] + 3]

        # ---- furniture is noticed live -------------------------------------------------------------------------
        reg = s.townreg
        res = None
        for n in people:
            e = mgr._home(n)
            bed = mgr.my_bed(n)
            if e is None or bed is None or w.get(*bed["p"]) in (None, 0):
                continue
            beds = [a for a in reg.anchors(e, "bed") if w.get(*a["p"]) not in (None, 0)]
            if len(beds) >= 1:
                res = (n, e, bed)
                break
        if res is None:
            check(False, "found someone with a bed at home")
        else:
            n, e, bed = res
            br = mgr.brains[n.id]
            # put them to bed, then take the bed away
            if br.current is not None:
                br.finish(mgr, interrupted=True)
            act = A.Sleep(anchor=bed)
            if act.start(n, mgr):
                act.phase = "do"
                act.on_arrive(n, mgr)
                br.current = act
            check(n.sleeping, "%s is asleep in their bed" % n.name)
            head, foot, f = list(bed["p"]), list(bed.get("ft") or bed["p"]), bed.get("f", 0)
            s.break_block(*head, cause=("player", p.id), drop=False)
            check(bed not in e["anchors"], "the broken bed is gone from the house's furniture")
            check(not n.sleeping and not isinstance(br.current, A.Sleep), "the sleeper woke up when the bed went")
            check((n.d.get("home") or {}).get("bed") != head, "they no longer count on that bed (now %s)" % (n.d.get("home") or {}).get("bed"))
            for a in list(reg.anchors(e, "bed")):
                if w.get(*a["p"]) not in (None, 0):
                    s.break_block(*a["p"], cause=("player", p.id), drop=False)
            check(mgr.my_bed(n) is None and not (n.d.get("home") or {}).get("bed"), "with every bed gone they know they have none")
            # put a bed back where theirs was: they take it
            want = (head[0] - foot[0], head[2] - foot[2])
            yaw = None
            for k in range(4):
                y_ = k * math.pi / 2
                if B.DIRS[facing_from_yaw(y_)] == want:
                    yaw = y_
            ok = yaw is not None and s.place_block(foot[0], foot[1], foot[2], B.bid("bed_blue"), None, yaw, 1, actor=("player", p.id))
            check(bool(ok), "a new bed was put in")
            placed = [a for a in reg.anchors(e, "bed") if a.get("placed")]
            check(bool(placed) and list(placed[0]["p"]) == head and list(placed[0].get("ft") or []) == foot,
                  "the house knows about the new bed (head %s, foot %s; expected %s, %s)" % (placed[0]["p"] if placed else None, placed[0].get("ft") if placed else None,
                                                                                               head, foot))
            check((n.d.get("home") or {}).get("bed") == head, "%s takes the new bed as theirs" % n.name)
            check(reg.anchor_ok(placed[0]) if placed else False, "and it checks out as real")

        # ---- pause meters ---------------------------------------------------------------------------------------
        cand = [n for n in mgr.active.values() if n.alive and not n.is_god() and not n.d.get("party") and n.age >= 12]
        n = cand[0]
        b = n.body
        b.hunger, b.thirst, b.energy = 0.5, 0.5, 0.5
        before = dict(n.mind.emotions)
        s._handle(conn, {"t": "npc_admin", "id": n.id, "op": "pause_meters", "on": True})
        check(dict(n.mind.emotions) == before, "pausing adds no feelings (no pride, nothing)")
        check(not n.is_god() and not b.god, "pausing is not God mode")
        check(mgr.detail(n.id).get("paused") is True, "the admin panel shows it paused")
        lo = [1.0, 1.0, 0.0]
        for _ in range(10):
            ticks(s, 100)
            lo = [min(lo[0], b.hunger), min(lo[1], b.thirst), max(lo[2], b.energy)]
            if b.hunger > 0.5 + 1e-9 or b.thirst > 0.5 + 1e-9 or b.energy < 0.5 - 1e-9:
                break
        check(b.hunger <= 0.5 + 1e-9 and b.thirst <= 0.5 + 1e-9 and b.energy >= 0.5 - 1e-9,
              "an hour later hunger %.3f, thirst %.3f, energy %.3f have not worn down" % (b.hunger, b.thirst, b.energy))
        s._handle(conn, {"t": "npc_admin", "id": n.id, "op": "pause_meters", "on": False})
        h0, t0_, e0, bl0 = b.hunger, b.thirst, b.energy, b.bladder
        ticks(s, 1000)
        moved = b.hunger > h0 + 0.004 or b.thirst > t0_ + 0.004 or b.energy < e0 - 0.004 or b.bladder > bl0 + 0.004
        check(moved, "unpaused, the meters run again (hunger %.3f->%.3f, thirst %.3f->%.3f)" % (h0, b.hunger, t0_, b.thirst))

        # ---- save & quit -----------------------------------------------------------------------------------------
        q0 = time.time()
        app.unload()
        dq = time.time() - q0
        check(dq < 15.0, "save & quit returned in %.1f s" % dq)
        check(not writer.busy(), "and everything was on disk by then")
        check(app.session is None, "the world is closed")
    finally:
        try:
            app.unload()
        except Exception:
            pass
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
