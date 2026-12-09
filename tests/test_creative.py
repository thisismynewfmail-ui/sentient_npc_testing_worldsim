"""Creative mode (F4) and NPC capsules (J), checked on the server:

  * creative mode holds the player's hunger, thirst, energy, stamina and health full (an injury heals at once),
    and switching back to survival lets them run again;
  * J on a person catches them in a capsule: they leave the world, aren't woken or simulated while inside, and
    the canister survives a save and reload;
  * J at a spot sets the last one caught down there - dazed (a few unsteady steps, looking around), surprised
    and remembering it - and then they get on with their life;
  * capsules only work in creative mode and the canister holds six.

    python tests/test_creative.py [seed]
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


def join(app, around=4):
    s = app.session
    s.stop()
    ws = FakeWS()
    conn = app.connect(ws)
    s._handle(conn, {"t": "join"})
    w = s.world
    p = s.player
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.wait_chunk(cx + dx, cz + dz, 30)
    return s, conn, ws


def ticks(s, n):
    for _ in range(n):
        s._tick(0.05)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import nav
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="creative_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Creative", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p = s.player
        w = s.world
        ticks(s, 400)
        mgr = s.npcs
        someone = next(n for n in mgr.active.values() if n.alive and not n.d.get("party"))
        ws.out.clear()
        s._handle(conn, {"t": "capsule", "op": "capture", "id": someone.id})
        check(someone.id in mgr.active and not p.capsules, "capsules need creative mode")

        # ---- creative mode holds everything full
        s._handle(conn, {"t": "creative", "on": True})
        check(p.gamemode == "creative" and p.hud()["creative"], "F4 turns creative mode on")
        b = p.body
        b.hunger, b.thirst, b.energy, b.stamina = 0.8, 0.7, 0.2, 0.1
        b.hit("l_shin", 30.0, "blunt", None)
        ticks(s, 20)
        check(b.hunger == 0 and b.thirst == 0 and b.energy == 1 and b.stamina == 1 and b.health() > 0.999,
              "hunger, thirst, energy, stamina and health stay full (health %.3f)" % b.health())

        # ---- J on a person: into a capsule
        c = nav.nearest_standable(w, int(someone.pos[0]) + 2, int(someone.pos[1]), int(someone.pos[2]), 2)
        p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
        nid, name = someone.id, someone.name
        s._handle(conn, {"t": "capsule", "op": "capture", "id": nid})
        check(nid not in mgr.active and mgr.index[nid]["state"] == "capsule" and [x["id"] for x in p.capsules] == [nid],
              "%s is caught in a capsule and gone from the world" % name)
        ticks(s, 400)
        check(nid not in mgr.active and mgr.index[nid]["state"] == "capsule", "and stays there (not woken up or simulated meanwhile)")
        job = mgr._bg_job(mgr.s.town_by_id[mgr.index[nid]["town"]], 60.0)
        check(nid not in [x["id"] for x in job["npcs"]], "the background simulation leaves them alone")

        # ---- the canister survives a save and reload
        app.unload()
        app.load_world("Creative")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, around=3)
        p, w, mgr = s.player, s.world, s.npcs
        check(p.gamemode == "creative" and [x["id"] for x in p.capsules] == [nid] and mgr.index[nid]["state"] == "capsule",
              "after a reload the capsule is still in the canister")
        check(any(m.get("t") == "capsules" and len(m.get("list", [])) == 1 for m in ws.out), "and the client is told what's in it")
        ticks(s, 60)
        check(nid not in mgr.active, "and they aren't back in the world")

        # ---- J at a spot: set down there, dazed
        cell = nav.nearest_standable(w, int(p.pos[0]) + 3, int(p.pos[1]), int(p.pos[2]), 2)
        s._handle(conn, {"t": "capsule", "op": "release", "x": cell[0], "y": cell[1], "z": cell[2]})
        n = mgr.active.get(nid)
        check(n is not None and math.dist(n.pos, (cell[0] + 0.5, cell[1], cell[2] + 0.5)) < 2.5 and not p.capsules,
              "J again sets them down where the player looks (%s)" % ([round(v, 1) for v in n.pos] if n else None))
        if n is not None:
            br = mgr.brains[nid]
            check(br.current is not None and br.current.name == "disoriented", "they come out dazed")
            check(n.mind.emotions.get("surprise", 0) > 0.5 and any(m.get("kind") == "uncanny" for m in n.mind.memories[-3:]),
                  "surprised, and they remember it (%s)" % n.speech)
            seen = set()
            for _ in range(320):
                s._tick(0.05)
                seen.add(n.anim)
            check("dizzy" in seen, "unsteady on their feet for a while (%s)" % sorted(seen))
            check(br.current is None or br.current.name != "disoriented", "and then they get on with things (%s)"
                  % (br.current.name if br.current else "deciding"))

        # ---- someone passed out: caught all the same, and they come out awake (dazed), never inside someone else
        ko = next((o for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)) if o.alive and not o.d.get("party")), None)
        if ko is not None:
            ko.body.consciousness = 0.1
            ko.body.unconscious = True
            ticks(s, 10)
            c = nav.nearest_standable(w, int(ko.pos[0]) + 1, int(ko.pos[1]), int(ko.pos[2]), 2)
            p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            kid_ = ko.id
            s._handle(conn, {"t": "capsule", "op": "capture", "id": kid_})
            check(kid_ not in mgr.active and any(x["id"] == kid_ for x in p.capsules), "someone passed out is caught all the same")
            other = next((o for o in mgr.active.values() if o.alive and not o.d.get("party")), None)
            at = (int(math.floor(other.pos[0])), int(math.floor(other.pos[1] + 0.05)), int(math.floor(other.pos[2]))) if other else cell
            p.pos = [at[0] + 2.5, at[1], at[2] + 0.5]
            s._handle(conn, {"t": "capsule", "op": "release", "x": at[0], "y": at[1], "z": at[2], "id": kid_})
            ko2 = mgr.active.get(kid_)
            check(ko2 is not None and not ko2.body.unconscious, "they come out awake, dazed but on their feet")
            if ko2 is not None and other is not None:
                check(math.hypot(ko2.pos[0] - other.pos[0], ko2.pos[2] - other.pos[2]) > 0.7,
                      "set down beside %s, not inside them (%.1f m apart)" % (other.name, math.hypot(ko2.pos[0] - other.pos[0], ko2.pos[2] - other.pos[2])))
            ticks(s, 300)

        # ---- the canister holds six
        caught = 0
        for o in list(mgr.active.values()):
            if caught >= 7:
                break
            if not o.alive:
                continue
            c = nav.nearest_standable(w, int(o.pos[0]) + 1, int(o.pos[1]), int(o.pos[2]), 2)
            if c:
                p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            before = len(p.capsules)
            s._handle(conn, {"t": "capsule", "op": "capture", "id": o.id})
            caught += 1 if len(p.capsules) > before else 0
        check(len(p.capsules) <= mgr.CAPSULE_MAX, "the canister holds at most %d (%d in it)" % (mgr.CAPSULE_MAX, len(p.capsules)))

        # ---- back to survival
        s._handle(conn, {"t": "creative", "on": False})
        h0 = p.body.hunger
        ticks(s, 1000)
        check(p.gamemode == "survival" and p.body.hunger > h0 and not p.body.god, "survival again: hunger rises (%.3f -> %.3f)" % (h0, p.body.hunger))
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
