# Architecture

## Processes and threads

`main.py` starts `sentient.app.App` and an HTTP + WebSocket server (`sentient/net/server.py`,
`sentient/net/websocket.py`) on one port; the browser loads `web/index.html` from it.

| Thread / process | Code | Job |
|---|---|---|
| HTTP + WebSocket threads | `net/server.py` | Serve files and `/api/*`; turn WebSocket messages into `session.inbox` entries |
| Game thread | `sim/session.py` `Session._loop` | 20 ticks per second (`TICK = 0.05`); everything in the world changes here, under `session.lock` |
| Chunk generators | `sim/world.py` (process pool, falls back to a thread) | Generate terrain chunks; results come back through `session._chunk_q` |
| LLM workers | `ai/llm.py` | Talk to an OpenAI-compatible endpoint; replies are posted to `session.inbox` as `_llm_reply` / `_moral` |
| Save writer | `persist/writer.py` | Writes save files in the background (see persistence.md) |

Rule: any code that is not the game thread must hold `session.lock` (an `RLock`) while it reads or changes
world state, or post a message to `session.inbox` for the game thread to handle. `App.http_get/http_post`
already take the lock for session endpoints.

The loop sleeps to the next 50 ms mark; a slow tick is caught up by the next ones (more than 0.5 s behind, ticks
are dropped), so the game runs slower than real time only when ticks take more than 50 ms on average. Python's full
garbage collection would stop it for 50-90 ms (more on a slower machine) at a moment of its own choosing, every 20 s or
so with a big town about: `Session._gc_settle` runs it where a pause goes unnoticed - as the loop starts (the world
just loaded) and right after each autosave - and freezes what is left (`gc.freeze`), so the collections in between
walk only what was made since. `stop()` unfreezes.

## The tick (`Session._tick`)

1. Drain `inbox` (client messages, LLM replies) and new chunks (`chunk_hooks`). While the player is on the road (fast
   travel) the tick stops here and hands over to `Travel.transit_step`: the world waits while the journey's hours are
   worked through, then goes on (see travel.md).
2. Advance the clock; the player's body ticks.
3. `entities.step` (dropped items), then every subsystem's `step(dt)` in order:
   `weather, townreg, economy, npcs, creatures, director, interact, explorers` (see explorers.md).
4. Broadcast block changes; every 2nd tick an entity snapshot (`ents`, 10 Hz, carries `tick`), every 10th a HUD
   update; every 200th tick chunk maintenance; autosave when due.

The NPC manager (`sim/npcs.py` `NPCManager.step`) updates every *active* NPC each tick (people within 72 m of
the player; the rest live on in the coarse background simulation in `sim/background.py`). Path searches share
a node budget per tick (`PATH_BUDGET`) and the update order rotates, so no tick stalls. With a crowd about (the 48
active people of a big town) a tick costs about 0.25 ms per person; most of it is the shared path budget, the body's
physiology and the senses. Work asked for over and over is kept: a town's spawn point (`TownRegistry.spawn_point`, a
whole town plan otherwise) per town record, the seats taken per `find_seat` call, node_ok's per-chunk cache read
straight from `PathSearch.step`. A town's background job
(`NPCManager.bg_dispatch`) covers the time since the town was last simulated, at most `BG_SPAN` (two game days) at a
time: a longer gap is caught up by the following jobs.

## Subsystems and hooks

A subsystem is any object in `session.subsystems`. The session calls these methods when present:

| Method | When |
|---|---|
| `step(dt)` | every tick |
| `save()` / `restore()` | saving / loading a world (`restore` must call `writer.flush()` first if it reads its own files) |
| `on_block_placed(x, y, z, bid, meta, actor)` / `on_block_broken(...)` | after world edits |
| `on_message(conn, msg)` | a client message; return True when handled |
| `http_get(path, q)` / `http_post(path, body)` | `/api/<path>`; return `(status, obj, kind)` or None |
| `shutdown()` | the world is unloaded |

To add a subsystem: create the class with a reference to the session, add it to `_init_subsystems` in
`sim/session.py`, and give it `save`/`restore` if it keeps state.

## What the browser receives

* `ents` (10 Hz): one record per nearby NPC/creature/item - position, yaw, `anim`, `pose`, `expr` (face),
  `em` (strongest feeling, for body language), `cold`, `pain`, `held`, `sit`, `sleep`, `speech`, `act` (label).
  `web/js/entities.js` interpolates them on the server's tick clock (see client.md). The `anim` sent is what the
  person is doing, except that a body moving over the ground faster than 0.5 blocks/s since the last snapshot (and
  short of a teleport) is sent as `walk` (`run` past 3.2) in place of a plain standing anim (`SHOW_AS_WALK`: idle,
  look_around) - whatever moved it (its own steps, a personal-space push): see `NPCManager._shown_anim`. Any other
  anim (talk, eat, work, kneel, fight...) is sent as it is: the browser's legs follow the motion it draws anyway, and
  swapping it for the snapshot or two a push lasts made the arms twitch to a walk and back. Only the snapshot changes; `n.anim`
  and everything decided from it stay as they are. An item in flight or sliding carries `v`, its velocity in
  blocks/s (gravity `entities.GRAV` = 22 pulls it down); an item at rest has none.
* `blocks`, chunk payloads, `hud`, `say`, `npc_reply`, `npc_menu`, `fx`, `combat` and window data.

Adding a field to an NPC snapshot: add it in `NPCManager.snapshots` (keep it small, round floats, omit it when
it has its default value) and read it in `entities.js` / `person.js`.
