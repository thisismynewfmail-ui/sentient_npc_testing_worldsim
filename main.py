"""Sentient World: Rust & Bloom - entry point.

Starts the local simulation server (HTTP + WebSocket on 127.0.0.1) and opens
the game in your browser.  Everything runs on this machine; the only outbound
connection the game ever makes is to the LLM endpoint configured in Settings.

    python main.py                 # start and open the browser
    python main.py --port 8765     # choose the port (the next free one is used if taken)
    python main.py --no-browser    # just run the server
    python main.py --data DIR      # where saves/settings live (default: ./userdata next to the program)
"""
import argparse
import multiprocessing
import os
import sys
import threading
import time
import webbrowser


def app_root():
    """Folder that contains the 'web' directory (works from source, PyInstaller and the bundled launcher)."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        if os.path.isdir(os.path.join(base, "web")):
            return base
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def default_data_dir(root):
    env = os.environ.get("SENTIENT_DATA")
    if env:
        return env
    if getattr(sys, "frozen", False) or os.environ.get("SENTIENT_EXE_DIR"):
        base = os.environ.get("SENTIENT_EXE_DIR") or os.path.dirname(sys.executable)
        return os.path.join(base, "SentientWorldData")
    return os.path.join(root, "userdata")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sentient World: Rust & Bloom")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--data", default=None)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    root = app_root()
    sys.path.insert(0, root)
    from sentient import GAME_TITLE, VERSION
    from sentient.app import App
    from sentient.net.server import serve
    data = args.data or default_data_dir(root)
    os.makedirs(data, exist_ok=True)
    app = App(root, data)
    srv, th, port = serve(app, os.path.join(root, "web"), args.host, args.port, args.verbose)
    url = "http://%s:%d/" % ("127.0.0.1" if args.host in ("0.0.0.0", "") else args.host, port)
    print("=" * 64)
    print(" %s  v%s" % (GAME_TITLE, VERSION))
    print(" Running at %s" % url)
    print(" Saves and settings: %s" % data)
    print(" Close this window (or press Ctrl+C) to quit. The world is saved automatically.")
    print("=" * 64)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    # closing the console window (Windows: SIGBREAK) or a terminate request: save, then stop. The handler only raises a
    # plain flag: setting the Event inside a signal handler could deadlock when a second signal arrives while the first
    # is still inside Event.set() (it holds the Event's lock), leaving the server running and its port taken
    import signal
    asked = []

    def _on_signal(*_):
        asked.append(1)

    for sig_name in ("SIGBREAK", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass
    try:
        while not app.shutdown_event.is_set() and not asked:
            time.sleep(0.25)
        app.shutdown_event.set()              # (from here, not from the handler: anyone waiting on it hears)
        print("Goodbye.")
    except KeyboardInterrupt:
        print("Saving and shutting down...")
    finally:
        try:
            app.unload()
            from sentient.persist import writer
            writer.flush()                    # every save is on disk before the process ends
        except Exception as e:
            print("save on exit failed:", e)
        try:
            srv.shutdown()
        except Exception:
            pass
    # Everything is saved and on disk.  Leave at once: a normal interpreter exit waits for the worker pools'
    # threads and processes, and one busy or stuck worker could keep the game window open (frozen) forever.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
