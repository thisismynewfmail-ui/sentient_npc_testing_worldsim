"""The game loop's safety nets: errors, a person whose update keeps failing, and the browser's questions about looks.

  * an error caught in the game loop is printed in full once, then only counted - one line with the count at most
    every REPEAT_EVERY seconds (and on flush), however often it fires and for however many people; each new error is
    printed in full; every one goes to <data>/errors.log, which is started afresh past LOG_MAX; report() outside an
    exception does nothing;
  * in a real world, a person whose update raises tick after tick lets go of what they were doing after three in a row
    (the next decision starts afresh) and goes on living; everyone else is updated all the while; the error is printed
    once and counted;
  * the browser's request for people's looks is always answered: a look for each person in the world, null for anyone
    who is not (gone to the background, never there, not even an id) - so the browser never waits for an answer that
    never comes (people met after a long walk stayed invisible) - and at most 40 at a time.

    python tests/test_robustness.py [seed]
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# ====================================================================================================== 1. errors
def t_errors():
    from sentient.core import errors
    tmp = tempfile.mkdtemp(prefix="errors_")
    clock = [1000.0]
    real_time = errors.time
    errors.time = types.SimpleNamespace(time=lambda: clock[0], strftime=time.strftime)
    log_max = errors.LOG_MAX
    try:
        errors.reset()
        errors.set_log_dir(tmp)
        out = io.StringIO()

        def broken(k):
            return {"a": 1}["b%d" % (k % 1)]          # the same KeyError, from the same line, every time

        def other():
            return 1 / 0

        def fire(fn, who, *a):
            try:
                fn(*a)
            except Exception:
                return errors.report("npc update", who=who, out=out)
            return None

        firsts = [fire(broken, "n%d" % (k % 5), k) for k in range(100)]
        text = out.getvalue()
        check(firsts[0] is True and not any(firsts[1:]) and text.count("Traceback") == 1 and "(n0)" in text,
              "an error is printed in full once (%d tracebacks for 100 times) and named with who it happened to"
              % text.count("Traceback"))
        check("happened" not in text, "... and its repeats are only counted, nothing printed within %d s" % errors.REPEAT_EVERY)
        clock[0] += errors.REPEAT_EVERY + 1
        fire(broken, "n1", 0)
        line = [ln for ln in out.getvalue().splitlines() if "happened" in ln]
        check(len(line) == 1 and "100 more times" in line[0] and "101 in all" in line[0] and "5 people" in line[0]
              and "KeyError" in line[0],
              "after %d s one line counts the repeats: %s" % (errors.REPEAT_EVERY, line[0] if line else None))
        n0 = len(out.getvalue())
        first_other = fire(other, None)
        check(first_other is True and out.getvalue()[n0:].count("Traceback") == 1 and "ZeroDivisionError" in out.getvalue()[n0:],
              "a different error is printed in full too")
        for k in range(7):
            fire(broken, "n2", k)
        n1 = len(out.getvalue())
        errors.flush(out)
        flushed = out.getvalue()[n1:]
        check("7 more times" in flushed and "ZeroDivision" not in flushed,
              "flush (on save and at shutdown) prints the repeats waiting to be told, and nothing for an error with none")
        c = errors.counts()
        key = next((k for k in c if k.startswith("KeyError at test_robustness.py")), None)
        check(key is not None and c[key] == 108 and any(k.startswith("ZeroDivisionError") for k in c),
              "counts() totals each error by where it happened (%s)" % c)
        with open(os.path.join(tmp, "errors.log"), encoding="utf-8") as f:
            log = f.read()
        check(log.count("Traceback") == 2 and "101 in all" in log and "in npc update (n0)" in log,
              "errors.log holds each error in full once and the repeat lines")
        check(errors.report("nothing") is False, "report() with no exception being handled does nothing")
        errors.LOG_MAX = 300
        errors.reset()
        fire(broken, "n9", 0)
        fire(other, "n9")
        check(os.path.exists(os.path.join(tmp, "errors.log.1")),
              "errors.log is started afresh past its size limit (the old one kept as errors.log.1)")
    finally:
        errors.LOG_MAX = log_max
        errors.time = real_time
        errors.set_log_dir(None)
        errors.reset()
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================================================== 2. in a world
def t_world(seed):
    from sentient.app import App
    from sentient.ai import actions as A
    from sentient.core import errors
    from test_captivity import join

    data = tempfile.mkdtemp(prefix="robust_")
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Robust", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a world is made (%s)" % app.job.get("error"))
        s, conn, ws = join(app)
        for _ in range(60):
            s._tick(0.05)
        mgr = s.npcs
        people = [n for n in mgr.active.values() if n.alive and mgr.brains.get(n.id)]
        check(len(people) >= 3, "people about the player (%d)" % len(people))
        if len(people) < 3:
            return

        # ---- someone whose update keeps raising - here because the way they were going is broken, outside the
        # action's own step (which the brain already catches)
        class BrokenWay(A.Action):
            name = "broken_way"
            label = "going somewhere"
            group = "idle"
            interruptible = False

            @property
            def mover(self):
                raise RuntimeError("a broken way")

            @mover.setter
            def mover(self, v):
                pass

            def start(self, npc, ctx):
                return True

            def step(self, npc, ctx, dt):
                return "run"

        n = people[0]
        others = people[1:]
        br = mgr.brains[n.id]
        if br.current is not None:
            br.finish(mgr, interrupted=True)
        br.current = BrokenWay()
        br.interrupt = None
        n.next_think = mgr.now() + 1e6                 # (nothing else to decide meanwhile: the broken way stays theirs)
        errors.reset()
        err = io.StringIO()
        real_err = sys.stderr
        sys.stderr = err
        before = {o.id: (list(o.pos), getattr(o, "next_think", 0.0)) for o in others}
        try:
            states = []
            for k in range(4):
                s._tick(0.05)
                states.append((br.current is not None and br.current.name, mgr._failing.get(n.id)))
        finally:
            sys.stderr = real_err
        text = err.getvalue()
        check(states[0][0] == "broken_way" and states[1][0] == "broken_way" and states[2][0] is False,
              "after three failing updates in a row they let go of what they were doing (%s)" % states)
        check(n.debug.get("recovered", "").startswith("dropped broken_way"), "... and say so in their debug view (%r)"
              % n.debug.get("recovered"))
        check(text.count("Traceback") == 1 and "RuntimeError: a broken way" in text and "(%s)" % n.id in text,
              "the error is printed once, with who it happened to (%d tracebacks)" % text.count("Traceback"))
        c = errors.counts()
        check(any(k.startswith("RuntimeError") and v == 3 for k, v in c.items()), "... and counted (%s)" % c)
        n.next_think = 0.0
        for _ in range(40):
            s._tick(0.05)
        check(n.id not in mgr._failing and n.alive and n.id in mgr.active,
              "they go on living: no more failures, a decision of their own (%s)" % (br.current.name if br.current else None))
        moved = sum(1 for o in others if o.alive and (list(o.pos) != before[o.id][0] or getattr(o, "next_think", 0.0) != before[o.id][1]))
        check(moved >= 1, "everyone else was updated all the while (%d of %d moved or thought)" % (moved, len(others)))

        # ---- the browser's request for looks: answered for everyone asked about
        gone = None
        for nid, sm in mgr.index.items():
            if nid not in mgr.active:
                gone = nid
                break
        ask = [others[0].id, others[1].id if len(others) > 1 else others[0].id, "n_nobody", 12] + ([gone] if gone else [])
        ws.out.clear()
        s._handle(conn, {"t": "npc_app", "ids": ask})
        ans = [m for m in ws.out if m.get("t") == "npc_app"]
        apps = json.loads(json.dumps(ans[-1]["apps"])) if ans else {}
        check(bool(ans) and isinstance(apps.get(others[0].id), dict) and apps[others[0].id],
              "the look of someone in the world is sent")
        check("n_nobody" in apps and apps["n_nobody"] is None and "12" in apps and apps["12"] is None
              and (gone is None or (gone in apps and apps[gone] is None)),
              "anyone not in the world is answered too, with null (never there, not an id, gone to the background: %s)" % gone)
        ws.out.clear()
        s._handle(conn, {"t": "npc_app", "ids": ["x%d" % k for k in range(60)]})
        ans = [m for m in ws.out if m.get("t") == "npc_app"]
        check(bool(ans) and len(ans[-1]["apps"]) == 40, "at most 40 at a time (%d)" % (len(ans[-1]["apps"]) if ans else 0))
    finally:
        if app is not None:
            try:
                app.unload()
            except Exception:
                pass
        shutil.rmtree(data, ignore_errors=True)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    t0 = time.time()
    t_errors()
    t_world(seed)
    print(("\n%d FAILED" % len(FAILS) if FAILS else "\nALL OK") + " in %.0fs" % (time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
