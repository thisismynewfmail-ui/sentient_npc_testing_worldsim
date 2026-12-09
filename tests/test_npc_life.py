"""NPC life regression test: people in a town look after themselves, keep their personal space, learn their
town, react to a crime, and can be talked into things - and what they remember survives a save.

    python tests/test_npc_life.py [seed] [game_hours]

Runs a fresh world without the LLM (template replies) for a game day (about two minutes) and checks:
  * nobody dies of thirst, hunger or cold, and hunger/thirst stay in a healthy range on average;
  * eating and drinking errands mostly succeed (walks to wells, pantries and shops don't fail);
  * standing people almost never overlap (personal space);
  * everyone knows where water and food are (the map of places), and memories accumulate;
  * a theft seen by a bystander leaves a 'witness' memory and an intention to report it;
  * a stranger asked politely and persistently agrees to follow - and really follows; the chat history
    comes back when the conversation window is reopened;
  * minds (memories, places, intentions, company meter) round-trip through save/load.
"""
import collections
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


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    hours = float(sys.argv[2]) if len(sys.argv) > 2 else 24.0
    from sentient.app import App
    from sentient.ai import brain as BR
    from sentient.ai import perception as P
    from sentient.life.mind import Mind
    data = tempfile.mkdtemp(prefix="npclife_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Life", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        ws = FakeWS()
        conn = app.connect(ws)
        s._handle(conn, {"t": "join"})
        p = s.player
        p.body.god = True
        w = s.world
        cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.request(cx + dx, cz + dz)
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.wait_chunk(cx + dx, cz + dz, 30)
        # count how errands end
        outcomes = collections.Counter()
        orig_step = BR.Brain.step

        def step(self, ctx, dt):
            act = self.current
            orig_step(self, ctx, dt)
            if act is not None and self.current is None and act.name in ("eat", "drink", "fetch_food", "buy", "sleep"):
                outcomes[(act.name, self.cooldown.get(act.name, 0) > ctx.now() + 25)] += 1
        BR.Brain.step = step
        ticks = int(hours * 50 / 0.05)
        overlaps = samples = 0
        staged = None
        seen = set()
        for i in range(ticks):
            s._tick(0.05)
            if i % 200 == 0:
                st = [n for n in s.npcs.active.values() if n.alive and not n.sitting and not n.sleeping]
                seen.update(n.id for n in s.npcs.active.values())
                for a in range(len(st)):
                    for b in range(a + 1, len(st)):
                        if abs(st[a].pos[1] - st[b].pos[1]) < 1.2:
                            samples += 1
                            if math.hypot(st[a].pos[0] - st[b].pos[0], st[a].pos[2] - st[b].pos[2]) < 0.5:
                                overlaps += 1
            # stage a theft in plain view of bystanders, a quarter of the way through
            if staged is None and i >= ticks // 4 and i % 100 == 0:
                people = [n for n in s.npcs.active.values() if n.alive and not n.sleeping and not n.body.unconscious]
                for v in people:
                    if v.profession in ("guard", "soldier"):
                        continue
                    # bystanders who can see it: in their line of sight and in front of them (nobody sees behind their back)
                    vis = [o for o in people if o is not v and o.profession not in ("guard", "soldier") and math.dist(o.pos, v.pos) < 18
                           and P.view_check(w, (o.pos[0], o.pos[1] + 1.6, o.pos[2]), s.npcs._view_yaw(o), (v.pos[0], v.pos[1] + 1.6, v.pos[2]),
                                            (v.pos[0], v.pos[1] + 1.1, v.pos[2]), 150.0, 40.0, 1.0)[0] > 0.3]
                    if len(vis) >= 2:
                        thief, witnesses = vis[0], vis[1:]
                        s.npcs.witness(v.pos, "theft", thief.id, v.id)
                        staged = (thief, witnesses)
                        break
        BR.Brain.step = orig_step
        # --- survival
        deaths = []
        for nid in seen:
            sm = s.npcs.index.get(nid)
            if sm and not sm.get("alive"):
                rec = s.npcs.load_record(nid) or {}
                deaths.append((rec.get("body") or {}).get("cause_of_death"))
        bad = [d for d in deaths if d in ("dehydration", "starvation", "hypothermia")]
        check(not bad, "nobody died of thirst, hunger or cold (%d people, deaths: %s)" % (len(seen), deaths or "none"))
        alive = [n for n in s.npcs.active.values() if n.alive]
        hun = sum(n.body.hunger for n in alive) / max(1, len(alive))
        thi = sum(n.body.thirst for n in alive) / max(1, len(alive))
        check(hun < 0.65 and thi < 0.65, "people eat and drink (average hunger %.2f, thirst %.2f)" % (hun, thi))
        tot = sum(v for (a, f), v in outcomes.items() if a != "sleep")
        failed = sum(v for (a, f), v in outcomes.items() if f and a != "sleep")
        check(tot > 0 and failed / tot < 0.35, "eating and drinking errands succeed (%d of %d failed)" % (failed, tot))
        check(samples > 0 and overlaps / samples < 0.01, "standing people keep their personal space (%d overlaps in %d samples)" % (overlaps, samples))
        # --- the map of places and memories
        knows = [n for n in alive if n.mind.places.known("water", s.clock.t, 0.0) and
                 (n.mind.places.known("food", s.clock.t, 0.0) or n.mind.places.known("pantry", s.clock.t, 0.0))]
        check(len(knows) >= len(alive) * 0.6, "people know where water and food are (%d of %d)" % (len(knows), len(alive)))
        mems = sum(len(n.mind.memories) for n in alive)
        check(mems > len(alive), "memories accumulate (%d memories for %d people)" % (mems, len(alive)))
        # --- the crime
        if staged:
            thief, witnesses = staged
            wm = [n for n in witnesses if any(m["kind"] == "witness" for m in n.mind.memories)]
            check(bool(wm), "a theft seen by bystanders is remembered (%d of %d witnesses)" % (len(wm), len(witnesses)))
            told = [n for n in s.npcs.active.values() if n.profession in ("guard", "soldier")
                    and any(m["kind"] == "report" for m in n.mind.memories)]
            pending = [n for n in witnesses if n.mind.intents.top("report")]
            print("     (guards told: %d, witnesses still meaning to report: %d)" % (len(told), len(pending)))
            check(bool(told) or bool(pending) or any(m.get("told") for n in witnesses for m in n.mind.memories),
                  "witnesses report it to a guard or mean to")
        else:
            print("skip  no bystanders in view for the staged theft this run")
        # --- talking someone into following
        # someone with no pressing need (a parched or exhausted person rightly sees to that first)
        calm = [x for x in alive if not x.d.get("party") and not x.sleeping and not x.body.unconscious
                and x.body.thirst < 0.55 and x.body.hunger < 0.6 and x.body.energy > 0.45 and x.age >= 16]
        for x in calm or alive:
            x.body.thirst = min(x.body.thirst, 0.3) if not calm else x.body.thirst
        n = min(calm or alive, key=lambda x: math.dist(x.pos, p.pos))
        n.pos = [p.pos[0] + 2.0, p.pos[1], p.pos[2]]
        for text in ("Hello there", "Will you follow me?", "Please, come with me", "Please follow me, I need your help",
                     "Please follow me - just for a while"):
            s.npcs.player_talk(n, text, conn)
            for _ in range(4):
                s._tick(0.05)
            if n.d.get("party"):
                break
        for _ in range(60):
            s._tick(0.05)
        br = s.npcs.brains[n.id]
        if not (n.d.get("party") and br.current is not None and br.current.name == "follow"):
            print("     party=%s in_party=%s scores=%s log=%s" % (n.d.get("party"), n.id in p.party, br.last_scores[:4],
                                                              n.d.get("chat_log", [])[-4:]))
        check(bool(n.d.get("party")) and n.id in p.party and br.current is not None and br.current.name == "follow",
              "a stranger talked round really follows (%s: %s)" % (n.d["first"], br.current.name if br.current else None))
        ws.out.clear()
        n.pos = [p.pos[0] + 2.0, p.pos[1], p.pos[2]]
        s.npcs.on_message(conn, {"t": "npc_interact", "id": n.id})
        menus = [m for m in ws.out if m.get("t") == "npc_menu"]
        check(bool(menus) and len(menus[-1].get("log", [])) >= 4, "the chat history comes back when the window reopens")
        # --- minds survive a save
        m = n.mind
        m2 = Mind.from_json(m.to_json())
        check(len(m2.memories) == len(m.memories) and len(m2.places.places) == len(m.places.places)
              and abs(m2.company - m.company) < 1e-3 and len(m2.intents.items) == len(m.intents.items),
              "memories, places, intentions and the company meter survive a save")
        old = Mind.from_json({"memories": [{"t": 1, "kind": "talk", "text": "hi", "who": "x", "where": None, "v": 0.1, "imp": 0.2}]})
        check(len(old.recall()) == 1, "minds from older saves still load")
    finally:
        try:
            app.unload()
        except Exception:
            pass
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "SOME CHECKS FAILED", time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
