"""The NPC Collar, checked on the server:

  * the player starts with it in hotbar slot 8 (and a world from before it gets one there too);
  * it can't be put on a child;
  * on a grown-up: the collar goes on, the player holds the chain, they are on it (the 'leashed' action) - and how
    they take it (come along, plead, dig their heels in, panic, fight) is theirs; they feel it, remember it, and
    believe they are being held;
  * walking away drags them along the chain: they never end up further than its length (and a little slack) away;
  * people who see someone led about on a chain take it as a crime;
  * the collar and the chain survive a save and reload, and they are still on it;
  * using it on them again takes it off: they react in their own way, remember it, mean to report it, and go back
    to what they were doing before (or run, or rage, as they are);
  * if the chain is let go of (the player far away), the collar stays on, and the chain can be picked up again.

    python tests/test_collar.py [seed]
"""
import math
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 778
    from test_captivity import join, ticks
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="collar_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Collar", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, mgr = s.player, s.world, s.npcs
        s.clock.t = ((s.clock.day + 11 / 24.0) - 0.25) * 1200.0           # late morning: good light to see by
        ticks(s, 200)
        slot = p.inv.slots[7]
        check(slot is not None and slot.get("k") == "npc_collar", "the player starts with the NPC Collar in slot 8 (%s)" % (slot or {}).get("k"))
        p.hotbar = 7

        def stand_by(o, off=1.2):
            c = nav.nearest_standable(w, int(math.floor(o.pos[0] + off)), int(math.floor(o.pos[1])), int(math.floor(o.pos[2])), 2)
            p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]

        # ---- never on a child
        kid = next((o for o in mgr.active.values() if o.alive and o.age < 16), None)
        if kid is not None:
            stand_by(kid)
            ws.out.clear()
            s._handle(conn, {"t": "collar", "id": kid.id})
            check(not kid.d.get("collar") and not p.leash, "it can't be put on a child (%s, %.0f)" % (kid.name, kid.age))
        # ---- on a grown-up
        n = None
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 20 and not o.d.get("party") and not o.sleeping:
                n = o
                break
        stand_by(n)
        ws.out.clear()
        prev_act = mgr.brains[n.id].current.name if mgr.brains[n.id].current else None
        s._handle(conn, {"t": "collar", "id": n.id})
        check(bool(n.d.get("collar")) and p.leash == n.id, "the collar goes on %s and the chain is in the player's hand" % n.name)
        check(any(m.get("t") == "leash" and m.get("id") == n.id for m in ws.out), "the client is told to draw the chain")
        check(p.inv.slots[7].get("on") == n.id, "the collar item knows whose neck it's on")
        br = mgr.brains[n.id]
        ticks(s, 10)
        check(br.current is not None and br.current.name == "leashed", "they're on the chain (%s; were %s)"
              % (br.current.name if br.current else None, prev_act))
        check(any(m.get("kind") == "captive" for m in n.mind.memories[-4:]), "and remember it")
        snap = next(x for x in mgr.snapshots(p.pos) if x["id"] == n.id)
        check(snap.get("collar") == 1 and snap.get("leash") is not None, "the snapshot shows the collar and the chain (%s)"
              % {k: snap.get(k) for k in ("collar", "leash")})
        # ---- a yank on the chain
        c3 = None
        for ang in range(0, 360, 30):
            cc = nav.nearest_standable(w, int(math.floor(n.pos[0] + math.cos(math.radians(ang)) * 3.5)), int(math.floor(n.pos[1])),
                                       int(math.floor(n.pos[2] + math.sin(math.radians(ang)) * 3.5)), 0)
            if cc and nav.find_path(w, (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2]))), cc, max_nodes=300):
                c3 = cc
                break
        if c3 is not None:
            p.pos = [c3[0] + 0.5, c3[1], c3[2] + 0.5]
            ticks(s, 10)
            d0 = math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2])
            s._handle(conn, {"t": "collar_tug"})
            stumble = False
            for _ in range(8):
                s._tick(0.05)
                stumble = stumble or n.anim == "dizzy"
            d1 = math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2])
            check(d1 < d0 - 0.5 and stumble, "a yank on the chain jerks them toward the player, stumbling (%.1f -> %.1f m)" % (d0, d1))
        modes = set()
        lines = set()
        # ---- walking away drags them along
        far = []
        # the player walks off along a real way (round corners, not through walls), about 8 m
        start = (int(math.floor(p.pos[0])), int(math.floor(p.pos[1] + 0.05)), int(math.floor(p.pos[2])))
        route = None
        for ang in range(0, 360, 30):
            gx = int(start[0] + math.cos(math.radians(ang)) * 9)
            gz = int(start[2] + math.sin(math.radians(ang)) * 9)
            g = nav.nearest_standable(w, gx, start[1], gz, 3)
            if g:
                pth = nav.find_path(w, start, g, max_nodes=2000)
                if pth and 6 < len(pth) < 16:
                    route = [(c[0] + 0.5, c[3], c[2] + 0.5) for c in pth]
                    break
        check(route is not None, "found a way to walk off along")
        pts = []
        for a_, b_ in zip(route, route[1:]):
            seg = max(1, int(math.dist(a_, b_) / 0.25))
            for i in range(seg):
                f = (i + 1) / seg
                pts.append([a_[0] + (b_[0] - a_[0]) * f, a_[1] + (b_[1] - a_[1]) * f, a_[2] + (b_[2] - a_[2]) * f])
        i = 0
        for k in range(60):
            # as in the game: past the chain's slack the player can't walk on (the client holds them back)
            if i < min(len(pts), 40) and math.hypot(pts[i][0] - n.pos[0], pts[i][2] - n.pos[2]) <= mgr.COLLAR_LEN + 1.3:
                p.pos = list(pts[i])
                i += 1
            ticks(s, 5)
            if br.current is not None and br.current.name == "leashed":
                modes.add(br.current.mode)
            if n.speech:
                lines.add(n.speech)
            far.append(math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2]))
        ticks(s, 80)
        dmax = max(far)
        check(dmax < mgr.COLLAR_LEN + 2.2, "walking away drags them along: never more than %.1f m away (chain %.1f m)" % (dmax, mgr.COLLAR_LEN))
        dend = math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2])
        check(dend < mgr.COLLAR_LEN + 1.3, "and they end up at the chain's end or closer (%.1f m)" % dend)
        print("     moods: %s; said: %s" % (sorted(modes), sorted(lines)[:4]))
        check(modes, "they take it their own way (%s)" % sorted(modes))
        st = getattr(n, "situ", {})
        ticks(s, 400)
        check(st.get("b", 0) > 0.3, "they believe they're being held (%.2f, %s)" % (st.get("b", 0), st.get("cues")))
        # ---- an onlooker sees it
        on = next((o for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, n.pos))
                   if o.alive and o is not n and o.age >= 16 and o.profession not in ("guard", "soldier")), None)
        from sentient.ai import perception as P
        spot = None
        for ang in range(0, 360, 20):
            for dd in (3, 2, 4):
                c = nav.nearest_standable(w, int(math.floor(n.pos[0] + math.cos(math.radians(ang)) * dd)), int(math.floor(n.pos[1])),
                                          int(math.floor(n.pos[2] + math.sin(math.radians(ang)) * dd)), 0)
                if c and P.raycast_visibility(w, (c[0] + 0.5, c[1] + 1.62, c[2] + 0.5), (n.pos[0], n.pos[1] + 1.4, n.pos[2])) > 0.5:
                    spot = c
                    break
            if spot:
                break
        if on is not None and spot is not None:
            on.pos = [spot[0] + 0.5, spot[1], spot[2] + 0.5]
            on.yaw = math.atan2(-(n.pos[0] - on.pos[0]), -(n.pos[2] - on.pos[2]))
            mgr.brains[on.id].switch(A.Idle(dur=30.0), mgr)
            for _ in range(100):
                on.look = ("ent", n.id)            # they stop and stare
                s._tick(0.05)
            check(n.id in (on.d.get("seen_collared") or {}), "someone who sees them on the chain takes it in (%s)" % on.name)
            check(any(m.get("kind") == "witness" and "kidnapping" in m.get("text", "") for m in on.mind.memories[-5:]),
                  "and saw a crime: %s" % next((m["text"] for m in on.mind.memories[::-1] if m.get("kind") == "witness"), None))

        # ---- through a save and reload
        nid = n.id
        app.unload()
        app.load_world("Collar")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, around=3)
        p, w, mgr = s.player, s.world, s.npcs
        ticks(s, 60)
        n = mgr.active.get(nid)
        check(n is not None and bool(n.d.get("collar")) and p.leash == nid, "after a reload the collar is on and the chain in hand")
        check(any(m.get("t") == "leash" and m.get("id") == nid for m in ws.out), "and the client is told so")
        br = mgr.brains[nid]
        check(br.current is not None and br.current.name == "leashed", "they're still on it (%s)" % (br.current.name if br.current else None))

        # ---- off again
        p.hotbar = 7
        stand_by(n, 1.0)
        ws.out.clear()
        s._handle(conn, {"t": "collar", "id": nid})
        check(not n.d.get("collar") and not p.leash and not p.inv.slots[7].get("on"), "using it again takes the collar off")
        how = (n.d.get("collar_off") or {}).get("how")
        check(how in ("flee", "rage", "relief", "cold"), "they react their own way (%s): \"%s\"" % (how, n.speech))
        check(any(m.get("kind") == "captive" and "chain" in m.get("text", "") for m in n.mind.memories[-4:]), "and remember being kept on a chain")
        rep = n.mind.intents.top("report")
        check(rep is not None and (rep.get("data") or {}).get("crime") == "kidnapping", "and mean to report it")
        cur = mgr.brains[nid].current
        check(cur is None or cur.name != "leashed", "no longer on the chain (%s)" % (cur.name if cur else None))
        ticks(s, 400)
        check((n.d.get("captive") or {}).get("b", 0) < 0.4, "the feeling of being held fades (%.2f)" % (n.d.get("captive") or {}).get("b", 0))

        # ---- the chain let go of, then picked up again
        stand_by(n, 1.0)
        s._handle(conn, {"t": "collar", "id": nid})
        check(p.leash == nid, "on again")
        p.pos = [p.pos[0] + 30, p.pos[1] + 30, p.pos[2]]          # far away (a fall, fast travel...)
        ticks(s, 10)
        check(not p.leash and bool(n.d.get("collar")), "far away the chain slips from the hand, but the collar stays on")
        stand_by(n, 1.0)
        s._handle(conn, {"t": "collar", "id": nid})
        check(p.leash == nid and bool(n.d.get("collar")), "and the chain can be picked up again")
        s._handle(conn, {"t": "collar", "id": nid})
        check(not n.d.get("collar"), "and the collar taken off")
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
