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

## Keeping old saves working

* New fields: give them a default when loading (`d.get("field", default)`, `setdefault`) and in `__init__`.
  `Body.from_json` copies any saved field over the defaults; `Mind.from_json` builds the new memory
  structures from whatever is there (`MemoryStore` adds ids, strength and tags to old plain memories).
* New garments, items and blocks: only append; never rename or reuse a key or block id.
* New wardrobe sets or person data: create them lazily the first time they are needed (nightwear is made on
  a person's first night if their wardrobe has none).
* If a format really must change, bump `VERSION` and convert on load.
