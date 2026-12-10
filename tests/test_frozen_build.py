"""buildhere/build.bat builds the game with PyInstaller. This test builds it the same way (on any OS) and plays
the frozen program: so a change that would only break the built exe (a module PyInstaller misses, a file read from
the source tree, worker processes that need freeze_support) shows up here.

    python tests/test_frozen_build.py          (1-3 min; needs PyInstaller: pip install pyinstaller)

Keep FLAGS in step with build.bat. Without PyInstaller the test says so and passes (skipped).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

SEP = ";" if os.name == "nt" else ":"
FLAGS = ["--noconfirm", "--clean", "--onefile", "--console", "--name", "SentientWorldSim",
         "--add-data", os.path.join(ROOT, "web") + SEP + "web", "--collect-submodules", "sentient", "--paths", ROOT]
fails = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def http(port, path, body=None, timeout=60):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = r.read()
        return json.loads(d) if r.headers.get("Content-Type", "").startswith("application/json") else d


def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("skip PyInstaller is not installed (pip install pyinstaller) - nothing to check")
        return 0
    from wsclient import WSClient
    work = tempfile.mkdtemp(prefix="sentient-frozen-")
    data = os.path.join(work, "data")
    proc = None
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, "-m", "PyInstaller"] + FLAGS + ["--distpath", os.path.join(work, "dist"),
                           "--workpath", os.path.join(work, "build"), "--specpath", os.path.join(work, "build"),
                           os.path.join(ROOT, "main.py")], capture_output=True, text=True, timeout=1200)
        exe = os.path.join(work, "dist", "SentientWorldSim" + (".exe" if os.name == "nt" else ""))
        check(r.returncode == 0 and os.path.isfile(exe), "PyInstaller builds the game with build.bat's recipe in %.0fs%s"
              % (time.time() - t0, "" if r.returncode == 0 else ": " + r.stderr[-600:]))
        if fails:
            return 1
        port = 8870 + os.getpid() % 100
        log = open(os.path.join(work, "server.log"), "w")
        proc = subprocess.Popen([exe, "--no-browser", "--port", str(port), "--data", data], stdout=log, stderr=subprocess.STDOUT)
        for _ in range(240):
            try:
                st = http(port, "/api/state", timeout=5)
                break
            except Exception:
                time.sleep(0.5)
        else:
            check(False, "the frozen server starts")
            return 1
        check(st.get("title"), "the frozen server starts (%s %s)" % (st.get("title"), st.get("version")))
        page = http(port, "/")
        check(isinstance(page, bytes) and b"<html" in page.lower(), "the client page comes from the bundle")
        check(b"class" in http(port, "/js/game.js"), "and its modules")
        t1 = time.time()
        check(http(port, "/api/new", {"name": "Frozen", "seed": 7, "size": 2048})["ok"], "a new world is started")
        while True:
            st = http(port, "/api/state")
            job = st.get("job") or {}
            if job.get("done") or job.get("error") or time.time() - t1 > 900:
                break
            time.sleep(1)
        check(not job.get("error") and st.get("session"), "the frozen program's worker processes create it (%.0fs)%s"
              % (time.time() - t1, (": " + str(job.get("error"))) if job.get("error") else ""))
        ws = WSClient("127.0.0.1", port)
        ws.wait(lambda m: m.get("t") == "hello", 30)
        ws.send({"t": "join"})
        w = ws.wait(lambda m: m.get("t") == "welcome", 60)
        check(w is not None, "the player joins")
        pos = w["player"]["pos"]
        ch = http(port, "/chunk?cx=%d&cz=%d&wait=20" % (int(pos[0]) >> 4, int(pos[2]) >> 4))
        check(isinstance(ch, bytes) and len(ch) > 1000, "chunks stream (%d bytes)" % len(ch))
        ents = ws.wait(lambda m: m.get("t") == "ents" and any(e.get("type") == "npc" for e in m.get("list", [])), 120)
        check(ents is not None, "people are about")
        check(isinstance(http(port, "/api/lore"), dict), "the chronicle answers")
        check(http(port, "/api/save", {}).get("ok"), "the world saves")
        http(port, "/api/shutdown", {})
        proc.wait(timeout=60)
        check(proc.returncode == 0, "and the program closes cleanly (exit %s)" % proc.returncode)
        proc = None
        log.close()
        text = open(os.path.join(work, "server.log"), encoding="utf-8", errors="replace").read()
        bad = [ln for ln in text.splitlines() if "Traceback" in ln or "Error" in ln]
        check(not bad, "no errors in the console (%s)" % bad[:3])
    finally:
        if proc is not None:
            proc.kill()
        shutil.rmtree(work, ignore_errors=True)
    print("ALL OK in %.0fs" % (time.time() - t0) if not fails else "%d FAILED" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
