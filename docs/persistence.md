# Saving and loading

## Where things are

A world lives in `<data>/saves/<name>/`:

| File | Written by | Contents |
|---|---|---|
| `world.json` | `Session.save` | seed, size, clock, day, version |
| `map.json`, `history.json` | world creation | the world map and the generated history |
| `player.json`, `entities.json` | `Session.save` | the player; dropped items |
| `npcs/<id>.json`, `npcs/_index.json` | `NPCManager.save` / `_write` | one record per person (body, mind with memories, places and intentions, wardrobe, chat log...), and a small index of everyone |
| `towns/<tid>.json`, `towns/aesthetics.json` | `TownRegistry.save` | buildings with anchors, town state; the beauty network |
| `economy.json` | `Economy.save` | markets, stores, companies, the price predictor |
| `growth.json` | `Interact.save` | crops and growing things |
| `chunks/c.<x>.<z>.bin` | `World.save` | edited chunks |

Settings and the profile live in `<data>/settings.json` and `<data>/profile.json`.

## The save writer (`sentient/persist/writer.py`)

`Session.save()` runs on the game thread (holding the lock, since the data keeps changing): each subsystem
turns its state into text with `json.dumps` (the fast C encoder) and hands it to `writer.write_json(path,
obj)`; chunks go through `writer.write_bytes`. One background thread writes the files, each atomically
(`path.tmp` then replace), in order. A path queued twice is written once with the newest data. Saving costs
the tick tens of milliseconds and never waits for the disk.

Rules:

* Read a save file back only after `writer.flush()` - every subsystem's `restore()` starts with it, loading a
  world flushes first, and so do deleting a world and the save list.
* To read one file that might still be queued, ask `writer.pending(path)` first (the chunk loader and
  `NPCManager.load_record` do).
* Never write save files with `open(...).write` from the game thread - use the writer.
* On exit `main.py` unloads the world and flushes before the process ends.

## Save & quit (`App.unload`)

1. `Session.stop()` ends the game loop (waits up to 5 s for the current tick).
2. `Session.save(lock_timeout=15)` writes everything; if the game thread were wedged it saves anyway after
   15 s instead of waiting forever.
3. `writer.flush()` - the reply to "Save & quit" is only sent once the save is on disk.
4. `Session.shutdown()` runs on a background thread: worker pools are retired with `core/pools.py`
   `retire()` (shutdown without waiting, then any worker process still alive a few seconds later is
   terminated). Shutting a process pool down can block on some systems; it must never hold up quitting.

Two rules keep the game thread (which holds `session.lock` while it ticks) from ever wedging:

* WebSocket sends never block it - each connection has a sender thread and a queue (`net/websocket.py`);
  a client that stops reading is dropped once 64 MB are waiting. (Before, a blocked `sendall` while the
  lock was held made "Save & quit" hang.)
* `World.request` hands work to the generator pool without holding the world lock (the pool's own thread
  needs that lock to deliver chunks).

On exit `main.py` saves, flushes, stops the HTTP server and leaves with `os._exit(0)`, so a busy worker
process can't keep the window open.

## Capsules

`player.json` keeps `gamemode` and the canister (`capsules`: id, name, appearance). A person in a capsule has
`state: "capsule"` in their record and in `npcs/_index.json`; `NPCManager.check_capsules` (on join) puts
anyone no longer in the canister back into their life and drops entries for people who no longer exist.

## Keeping old saves working

* New fields: give them a default when loading (`d.get("field", default)`, `setdefault`) and in `__init__`.
  `Body.from_json` copies any saved field over the defaults; `Mind.from_json` builds the new memory
  structures from whatever is there (`MemoryStore` adds ids, strength and tags to old plain memories).
* New garments, items and blocks: only append; never rename or reuse a key or block id.
* New wardrobe sets or person data: create them lazily the first time they are needed (nightwear is made on
  a person's first night if their wardrobe has none).
* If a format really must change, bump `VERSION` and convert on load.
