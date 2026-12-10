"""Background save writer.

Saving used to stop the world: every subsystem encoded its JSON with the slow pure-Python
encoder (``json.dump`` into a file) and wrote files while the game lock was held. Now:

* the game thread turns state into text with ``json.dumps`` (the fast C encoder) - this has to
  happen while the lock is held, because the game keeps changing the data;
* the text/bytes are handed to one writer thread that does the disk work, atomically
  (write ``path.tmp`` then ``os.replace``), in the order they were queued.

A path queued twice is only written once, with the newest data. Readers that might race a
pending write (a chunk unloaded and loaded again straight away) ask ``pending(path)`` first.
Call ``flush()`` before reading a whole save back (loading a world, deleting it, quitting).

Use it from new code like this::

    from ..persist import writer
    writer.write_json(path, obj)          # queued, returns at once
    writer.write_bytes(path, data)
    writer.flush()                        # wait until everything queued is on disk
"""
import json
import os
import threading
import traceback

from ..core import errors

_lock = threading.Condition()
_data = {}            # path -> bytes waiting to be written
_order = []           # paths in queue order
_busy = 0             # writes in progress (taken from the queue, not yet replaced)
_thread = None


_warned = set()


def _fallback(o):
    """A value JSON can't hold (a runtime object that slipped into saved state): leave it out - with a warning,
    once per kind - rather than lose the whole file."""
    kind = type(o).__name__
    if kind not in _warned:
        _warned.add(kind)
        print("save: left out a %s that can't be saved (a runtime object in saved data)" % kind)
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    return None


def dumps(obj):
    """Compact JSON text with the C encoder (json.dump to a file uses the slow Python one)."""
    return json.dumps(obj, separators=(",", ":"), default=_fallback)


def write_bytes(path, data, sync=False):
    if isinstance(data, str):
        data = data.encode("utf-8")
    if sync:
        _write_now(path, data)
        return
    global _thread
    with _lock:
        if path not in _data:
            _order.append(path)
        _data[path] = data
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, name="save-writer", daemon=True)
            _thread.start()
        _lock.notify_all()


def write_json(path, obj, sync=False):
    write_bytes(path, dumps(obj), sync)


def pending(path):
    """Bytes queued for path that are not on disk yet (or None)."""
    with _lock:
        return _data.get(path)


def busy():
    with _lock:
        return bool(_data) or _busy > 0


def flush(timeout=60.0):
    """Wait until every queued write is on disk."""
    with _lock:
        _lock.wait_for(lambda: not _data and _busy == 0, timeout=timeout)


def _write_now(path, data):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _run():
    global _busy
    while True:
        with _lock:
            _lock.wait_for(lambda: bool(_order), timeout=30.0)
            if not _order:
                continue
            path = _order.pop(0)
            data = _data.get(path)
            _busy += 1
        try:
            if data is not None:
                _write_now(path, data)
        except Exception:
            errors.report("writing " + os.path.basename(str(path)))
        finally:
            with _lock:
                # a newer copy may have been queued while we wrote: keep that one
                if _data.get(path) is data:
                    _data.pop(path, None)
                elif path in _data and path not in _order:
                    _order.append(path)
                _busy -= 1
                _lock.notify_all()
