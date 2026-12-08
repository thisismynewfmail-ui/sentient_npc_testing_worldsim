"""End-to-end smoke test of the server: create a world, join over WebSocket, stream chunks,
watch NPCs wake up, talk to one, use the admin panel, trade stock, save, quit and reload.

    python tests/smoke_server.py            (about a minute; uses a temporary data folder)

The LLM endpoint is pointed at an unreachable address on purpose, so the offline behaviour
(phrasebook replies, built-in decisions) is what gets exercised.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from wsclient import WSClient  # noqa: E402


def http(port, path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
        return r.status, (json.loads(data) if r.headers.get("Content-Type", "").startswith("application/json") else data)


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        raise SystemExit(1)


def main():
    import multiprocessing
    multiprocessing.freeze_support()
    from sentient.app import App
    from sentient.net.server import serve
    data = tempfile.mkdtemp(prefix="sentient-smoke-")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["endpoint"] = "http://127.0.0.1:9/v1"
        app.llm.configure()
        srv, th, port = serve(app, os.path.join(ROOT, "web"), "127.0.0.1", 8851)
        t0 = time.time()
        check(http(port, "/api/new", {"name": "Smoke", "seed": 99, "size": 2048})[1]["ok"], "world creation started")
        while True:
            st = http(port, "/api/state")[1]
            job = st.get("job") or {}
            if job.get("done") or job.get("error"):
                break
            time.sleep(0.5)
        check(not job.get("error") and st["session"], "world created in %.1fs" % (time.time() - t0))
        ws = WSClient("127.0.0.1", port)
        ws.wait(lambda m: m.get("t") == "hello")
        ws.send({"t": "join"})
        wel = ws.wait(lambda m: m.get("t") == "welcome")
        pos = wel["player"]["pos"]
        check(ws.wait(lambda m: m.get("t") == "inv")["inv"]["slots"][0] is not None, "player has a starter kit")
        cx, cz = int(pos[0]) >> 4, int(pos[2]) >> 4
        got = 0
        for dx in range(-2, 3):
            for dz in range(-2, 3):
                for _ in range(30):
                    code, body = http(port, "/chunk?cx=%d&cz=%d&wait=3" % (cx + dx, cz + dz))
                    if code == 200:
                        got += 1
                        break
                    time.sleep(0.2)
        check(got == 25, "25 chunks streamed")
        npcs = {}
        end = time.time() + 20
        while time.time() < end and len(npcs) < 3:
            ws.send({"t": "input", "p": pos, "yaw": 0, "pitch": 0, "ground": True})
            try:
                m = ws.wait(lambda m: m.get("t") == "ents", timeout=1.0)
            except Exception:
                continue
            for e in m["list"]:
                if e["type"] == "npc":
                    npcs[e["id"]] = e
        check(len(npcs) >= 1, "%d people woke up near the player" % len(npcs))
        nid, n = min(npcs.items(), key=lambda kv: (kv[1]["p"][0] - pos[0]) ** 2 + (kv[1]["p"][2] - pos[2]) ** 2)
        ws.send({"t": "input", "p": [n["p"][0] + 1.5, n["p"][1], n["p"][2]], "yaw": 0, "pitch": 0, "noclip": True})
        time.sleep(0.3)
        ws.send({"t": "npc_interact", "id": nid})
        menu = ws.wait(lambda m: m.get("t") == "npc_menu", timeout=5)
        check("talk" in menu["menu"], "interaction menu for %s" % menu["name"])
        ws.send({"t": "npc_talk", "id": nid, "text": "Hello there, how are you?"})
        rep = ws.wait(lambda m: m.get("t") == "npc_reply" and m.get("id") == nid, timeout=30)
        check(bool(rep.get("text")), "reply: %s" % rep.get("text"))
        ws.send({"t": "npc_admin", "id": nid, "op": "set_age", "age": 44})
        insp = ws.wait(lambda m: m.get("t") == "npc_inspect", timeout=5)["data"]
        check(abs(insp["age"] - 44) < 0.01, "admin set age to 44 and the NPC noticed: %s" % (insp["thoughts"][-1:] or insp["emotions"]))
        ws.send({"t": "market_open"})
        mk = ws.wait(lambda m: m.get("t") == "market", timeout=5)["view"]
        tick = mk["companies"][0]["t"]
        ws.send({"t": "stock_buy", "tick": tick, "n": 1})
        res = ws.wait(lambda m: m.get("t") == "market" and m.get("msg"), timeout=5)
        check(res.get("ok"), "stock trade: %s" % res.get("msg"))
        ws.send({"t": "craft", "rid": "sticks", "src": "inv", "n": 1})
        inv = ws.wait(lambda m: m.get("t") == "inv" and any(s and s["k"] == "stick" for s in m["inv"]["slots"]), timeout=5)
        check(inv is not None, "crafted sticks from planks")
        check(http(port, "/api/save", {})[1]["ok"], "saved")
        check(http(port, "/api/quit", {})[1]["ok"], "quit to menu")
        check(http(port, "/api/load", {"dir": "Smoke"})[1]["ok"], "reload started")
        while True:
            st = http(port, "/api/state")[1]
            if (st.get("job") or {}).get("done"):
                break
            time.sleep(0.3)
        check(st["world"] == "Smoke", "reloaded")
        http(port, "/api/quit", {})
        srv.shutdown()
        print("all good in %.1fs" % (time.time() - t0))
    finally:
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    main()
