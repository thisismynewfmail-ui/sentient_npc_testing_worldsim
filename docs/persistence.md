# Saving and loading

## Where things are

A world lives in `<data>/saves/<name>/`:

| File | Written by | Contents |
|---|---|---|
| `world.json` | `Session.save` | seed, size, clock, day, version; the world options (`world_options`, all of them) and the world's type for the Load list (`world_type`) |
| `map.json`, `history.json` | world creation | the world map and the generated history; each keeps the world options it depends on that differ from the defaults (`opts`; absent in every older world and every world made with the defaults - see worldgen.md) |
| `player.json`, `entities.json` | `Session.save` | the player (with the towns visited, for fast travel, the world map's view and its marker); dropped items |
| `npcs/<id>.json`, `npcs/_index.json` | `NPCManager.save` / `_write` | one record per person (body, mind with memories, places and intentions, wardrobe, chat log...), and a small index of everyone (and `pop_q`: towns woken but not yet peopled, raised again after a reload) |
| `towns/<tid>.json`, `towns/aesthetics.json` | `TownRegistry.save` | buildings with anchors, town state; the beauty network |
| `towns/_dormant.json` | `TownRegistry.save` | the largest worlds only: the towns still asleep (not surveyed, nobody living there yet); missing means every town is awake |
| `economy.json` | `Economy.save` | markets, stores, companies, the price predictor |
| `growth.json` | `Interact.save` | crops and growing things |
| `creatures.json` | `CreatureManager.save` | regions (which chunks' animals were taken, capacities, places), every group of animals (folded ones with their animals), every live wild or kept animal - see wildlife.md |
| `weather.json` | `Weather.save` | the weather grid, snow depth, wet ground and frost per cell, air masses, cyclones, an admin override, the weather's random state (see weather.md) |
| `displays.json` | `DisplayStands.save` | the NPC Display Stands: `{"v": 1, "stands": {"x,y,z": {occ, by, t, col}}}` - each stand's occupant, who placed it and when, and its energy colour (the stand's own record is its tile) |
| `chunks/c.<x>.<z>.bin` | `World.save` | edited chunks, with their tiles (a sign's `text`, its `plot`, `by`: the player's id on a sign they put up or wrote on first, `"owner"` once a shop's owner worded it) - see "Which chunks are saved" |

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

## Which chunks are saved

A chunk is saved (when the world is saved, and when it unloads) only once it is `touched`: an edit by the player, a
person, the builders, the water or growing plants went into it (`World.set`). Every other chunk is generated afresh
from the seed each time it loads - with the towns' newest buildings, from their overrides. The weather's edits (cause
`("weather", ...)`, `world.UNTRACKED`) do not touch a chunk: snow, the plants it buries and the ice on still water
follow `weather.json`, and the weather lays them on a chunk as it arrives, before anyone can see it (`World.prepare`
hooks, `Weather.prepare_chunk`). So a long winter does not fill `chunks/` with snowed-on chunks, nor freeze them on disk
away from the town's later building work. A chunk saved for other reasons keeps its snow, ice and buried plants in its
file and is brought up to date the same way when it is read back. (Worlds saved before this kept every chunk the weather
had changed; those files stay and load as they are.) A building a town finishes while one of its chunks lies saved on
disk is written into that chunk once when it next loads (`state["replay"]`, see building.md).

`World.prepare` hooks run on whatever thread delivers a chunk (the generator pool's, an HTTP thread, the game thread):
they may change only that chunk (straight through `Chunk.set`) and must copy anything of the game's they read in one go.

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

## People in the world keep their place

`NPCManager.sync_record` keeps each person's record and index entry in step - exact position (`pos`,
`pos_valid`), where they are (`loc`) and what they are doing (`ctx`: asleep, seated, the action and its
anchor, facing) - on every save, when they go to the background, and every half minute of play. Activation puts
them back exactly where they were (`activate`: snapped to standable ground only if they would be stuck in a
block) and `_resume` picks the activity up again (back in bed asleep, at work, on the chain...). The
background simulation invalidates the exact spot only when it really moves someone somewhere else.

Also kept with a person: a body (`d["corpse"]`, in the index too) until it is gone; `d["captive"]` (belief,
blame, since when, tries, hope - see npc-mind.md); `d["placed"]`; `d["collar"]` (by whom, when, and what they
were doing before); `d["lkp"]` (where they last saw people). The player keeps `leash` (whose chain is in hand)
and `kit` (the starter-kit version: a world from before the NPC Collar gets one in slot 8 on load).

### Coming back after a load

`NPCManager.restore` marks everyone who was in the world at save time `resume` (`resume_ids`). The activation pass
wakes them first, wherever they are, and `_bg_job` / `_merge_bg` leave them alone until then (the flag is dropped
once they are active, or if the player goes beyond `RELEASE_RADIUS` of them). People and bodies away from their
own town are kept in `loose` and woken by their own position (the pass otherwise only looks through towns near
the player). `sm["pinned"]` (held: collared, shut in and aware of it, or held in a Display Stand's field) keeps the background simulation off
someone entirely while the player is away.

## Fast travel

`player.json` keeps `visited` (the ids of the towns the player has been inside). A save without it (from before fast
travel) starts with the start town, the town the player stands in, their home's town and their bed's town
(`Travel._init_visited`). A journey is never saved half-way: `Session._save_locked` finishes it first
(`Travel.finish_now`), so the clock, the player's place and everything the journey caught up are saved together. Each
town's `bg_t` (in its town state) is the time its background life has been simulated to; after a long jump it may lag
the clock and is caught up by the next jobs (see travel.md).

`player.json` keeps the map's address book (`bookmarks`: at most 40 places - towns, sites, spots - checked on load by
`player.clean_bookmarks`; an older save has an empty book) and what is on the player's map too: `discovered` (the ids of the towns they have come within sight of)
and `found_sites` ("site:<id>" of the sites of the lost age they have come upon themselves); a save without them (older)
starts from its visited towns and fills the rest in quietly at the first look about (`Travel.look_about`, travel.md).

`player.json` also keeps `map_view` (`{"cx", "cz", "scale"}`: where the world map was looking and how far it was zoomed when
it was last closed) and `marker` (`{"x", "z", "y"}`: the map marker, y the ground height by the world map; null when none).
Both are checked on load (`player.clean_map_view`, `clean_marker`: anything that is not numbers is dropped) and a save
without them (older) opens the map on the player with no marker. `Session.stop` handles any `map_view` / `map_marker`
message still in the inbox before the final save, so the view sent as the map closed just before "Save & quit" is kept.
Creative flight (`player.flying`) is not saved: a reload starts on your feet.

## Capsules

`player.json` keeps `gamemode` and the canister (`capsules`: id, name, appearance). A person in a capsule has
`state: "capsule"` in their record and in `npcs/_index.json`, with their real needs (`capture` writes them into the index,
so time stands still for them); `NPCManager.check_capsules` (on join) puts anyone no longer in the canister back into
their life and drops entries for people who no longer exist.

## NPC Display Stands

* **The tile** (in the chunk, the source of truth for a stand): `{"type": "display", "v", "by", "t", "occ", "name",
  "since", "cool", "cfg"}` - `v` goes up by one on every change, `cool` is the clock time until which a field freed by a
  rescuer recovers, `cfg` the settings (`display_cfg.clean_cfg`d on every read). A tile is never edited in place (the
  HTTP thread may be serialising it for a chunk payload): `DisplayStands._bump` copies it and `World.update_tile` swaps it
  in (`notify=False`: no re-mesh). The browser gets `chunk.client_tile` (a copy, `cfg` copied too).
* **`displays.json`**: the registry of stands (above), rebuilt from the tiles of loaded chunks; `col` lets a stand broken
  after its tile is gone still break in its own colour.
* **The held person's record** `n.d["display"]` (saved with them): `at` (the stand's cell), `by` (the captor), `t`
  (clock time put in), `how`, `from`, `town`, `preg0`; the values the field holds them at (`h`, `arm`, `leg`, `hip`,
  `tilt`), the room limits `lim`, `sheath`, `spin`, `peak`, `last`; and the mind's `fat`, `fpk`, `shown`, `v`, `flags`,
  `seen`. A pregnancy carries `body.pregnant["paused"]`. The index mirrors the hold (`sm["display"] = [x, y, z]`, `sm["pinned"]`:
  the background life leaves them alone) and their needs are the frozen ones. Back in the world they are activated in the
  field at the same point; a record whose stand was broken while they were away, or that is damaged (no usable cell),
  is let go beside where the stand was. `n.disp_rt` (the transient state) is never saved.
* **`player.json`**: `display_presets` (`{name: cfg}`, at most 12, cleaned on load) and `kit` 4 (the stand given once).

## Keeping old saves working

* New fields: give them a default when loading (`d.get("field", default)`, `setdefault`) and in `__init__`.
  `Body.from_json` copies any saved field over the defaults; `Mind.from_json` builds the new memory
  structures from whatever is there (`MemoryStore` adds ids, strength and tags to old plain memories).
* New garments, items and blocks: only append; never rename or reuse a key or block id.
* New wardrobe sets or person data: create them lazily the first time they are needed (nightwear is made on
  a person's first night if their wardrobe has none).
* People of the Neon Prefectures and the Elder Remnant from saves made before those peoples had clothes of their
  own carry no `dress_v`: when their record is first loaded (`NPC.__init__` -> `clothing.refresh_wardrobe`) they
  get a wardrobe of their people's clothes, the same for the same person every time, and change into it if they
  were wearing one of their own old outfits (given or found clothes, being half dressed, and the dead are left as
  they are). New records get `dress_v` at birth. A baby of theirs gets a newborn's clothes of their people only if
  that is what they had; a toddler dressed like any child gets a child's wardrobe.
* Babies born in play before newborns had anything over their legs (a little top over underwear) get what their
  people put over a baby's legs added to their newborn's clothes when their record is loaded (`clothing.cover_newborn`,
  the same garment every time), and anyone who has outgrown their clothes (a newborn's at `clothing.BABY_AGE`)
  gets a wardrobe for their age when they come into the world (`NPCManager.outgrow`).
* Garments are told apart by their `seed`: a person's wardrobe sets are their own clothes, everything else they have
  is in their outfit or pockets (see npc-mind.md). Records keep the same fields - nothing new to default.
* If a format really must change, bump `VERSION` and convert on load.
* The writer never fails a whole file for one bad value: anything that isn't JSON (a runtime object left in a
  dict) is skipped with a warning (`writer._fallback`) - but keep runtime objects out of saved dicts anyway
  (towns cache blueprints outside the project records for this reason).
