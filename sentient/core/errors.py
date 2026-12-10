"""Errors caught in the game loop: each new error in full once, then a count of its repeats.

The game loop catches exceptions so that one broken person or subsystem never stops the world. A bug
that fires every tick (twenty times a second, perhaps for several people at once) used to print the
same traceback over and over, burying everything else in the console. report() prints each distinct
error (its exception type and the innermost frames where it was raised) in full the first time, and
after that only a one-line count of its repeats, at most every REPEAT_EVERY seconds. Every distinct
error also goes to <data folder>/errors.log, so it can be attached to a bug report.

    try:
        step()
    except Exception:
        errors.report("npc update", who=n.id)
"""
import os
import sys
import threading
import time
import traceback

REPEAT_EVERY = 30.0          # seconds between the one-line summaries of an error that keeps happening
LOG_MAX = 2_000_000          # errors.log is started afresh (the old one kept as errors.log.1) past this size

_lock = threading.Lock()
_seen = {}                   # signature -> {"n": repeats since the last line, "total", "t": last line, "who": set}
_log_path = None


def set_log_dir(path):
    """Write distinct errors to <path>/errors.log (None: console only)."""
    global _log_path
    _log_path = os.path.join(path, "errors.log") if path else None


def _signature(etype, tb):
    frames = traceback.extract_tb(tb)[-3:]
    return (etype.__name__,) + tuple((os.path.basename(f.filename), f.lineno, f.name) for f in frames)


def _where(sig):
    if len(sig) > 1:
        f, ln, name = sig[-1]
        return "%s:%d in %s" % (f, ln, name)
    return "?"


def _append_log(text):
    if not _log_path:
        return
    try:
        if os.path.exists(_log_path) and os.path.getsize(_log_path) > LOG_MAX:
            os.replace(_log_path, _log_path + ".1")
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(text)
            if not text.endswith("\n"):
                f.write("\n")
    except OSError:
        pass


def report(where="", who=None, out=None):
    """Report the exception being handled. Returns True the first time this error is seen."""
    etype, exc, tb = sys.exc_info()
    if etype is None:
        return False
    out = out or sys.stderr
    sig = _signature(etype, tb)
    now = time.time()
    with _lock:
        rec = _seen.get(sig)
        if rec is None:
            _seen[sig] = {"n": 0, "total": 1, "t": now, "who": {who} if who is not None else set()}
            head = "[error%s%s] %s" % ((" in " + where) if where else "", (" (%s)" % who) if who is not None else "",
                                       time.strftime("%Y-%m-%d %H:%M:%S"))
            text = "".join(traceback.format_exception(etype, exc, tb))
            try:
                print(head, file=out)
                print(text, end="", file=out)
                print("[error] if this happens again it is counted, with a line every %d s" % REPEAT_EVERY, file=out)
                out.flush()
            except Exception:
                pass
            _append_log(head + "\n" + text)
            return True
        rec["n"] += 1
        rec["total"] += 1
        if who is not None and len(rec["who"]) < 50:
            rec["who"].add(who)
        if now - rec["t"] >= REPEAT_EVERY:
            _summary(sig, rec, now, out)
        return False


def _summary(sig, rec, now, out):
    msg = "[error] the %s at %s happened %d more time%s in the last %d s (%d in all%s)" % (
        sig[0], _where(sig), rec["n"], "" if rec["n"] == 1 else "s", round(now - rec["t"]), rec["total"],
        (", %d people" % len(rec["who"])) if len(rec["who"]) > 1 else "")
    rec["n"] = 0
    rec["t"] = now
    try:
        print(msg, file=out)
        out.flush()
    except Exception:
        pass
    _append_log(time.strftime("%Y-%m-%d %H:%M:%S ") + msg)


def flush(out=None):
    """Print the pending repeat counts (on save and at shutdown)."""
    out = out or sys.stderr
    now = time.time()
    with _lock:
        for sig, rec in _seen.items():
            if rec["n"]:
                _summary(sig, rec, now, out)


def counts():
    """{'KeyError at npcs.py:2480 in clothes_source': total} for the debug panel and tests."""
    out = {}
    with _lock:
        for sig, rec in _seen.items():
            k = "%s at %s" % (sig[0], _where(sig))
            out[k] = out.get(k, 0) + rec["total"]
    return out


def reset():
    with _lock:
        _seen.clear()
