# Fast travel and the time a journey takes

The player can travel from the world map to any town they have been inside. The journey is not a teleport: it takes
the time walking (or riding) that road would take, the clock moves on by exactly that much, and everything in the world
lives through those hours - the people left behind, the towns, the markets, the weather and the season, the wild
animals, the expeditions far away, crops, items on the ground, the travellers' own bodies. While the player is on the
road the world waits: the journey's hours are worked through over a few ticks, then the player is set down safely.

Files: `sentient/sim/travel.py` (the `Travel` subsystem), `sentient/sim/session.py` (the hooks: `_tick`, `_handle`,
`_save_locked`), `sentient/sim/npcs.py` (`bg_dispatch`, `bg_collect`, `BG_SPAN`), `sentient/sim/player.py`
(`visited`), `web/js/map.js` (visited towns, the travel panel, live explorers), `web/js/travel.js` (the screen on the
road), `tests/test_fast_travel.py`, `tools/travel_shots.mjs`.

## How it works

### Visited towns

`Travel.step` looks every second at the town the player is in (`TownRegistry.town_at`); a known town not yet in
`player.visited` is added, with a note that it is now on the map. Hidden towns count only once discovered
(`Session.town_known`). A save without the field (older than fast travel) starts with the start town, the town the
player stands in, their home's town and their bed's (`_init_visited`).

### The plan (`Travel._compute`, `GET /api/travel/plan?to=<town id>`)

* **Where the journey ends** (`arrival_target`): the player's respawn point if it is in that town - the waypoint if one
  is set there, else beside the bed they sleep in (`player.spawn` set by a bed) - otherwise the town's centre
  (`centre`): the seat of the realm in a capital (palace, longhall, the prefectural tower), else the square, the market
  hall, the town hall, the temple...
* **The way**: `routes.plan_route` over the world map from the player to that point; a gap the land route cannot close
  (an island) is crossed by boat (`FERRY` blocks per second after `FERRY_WAIT`).
* **The pace**: `travel.WALK`, your own sustained pace on foot over open grass (3 blocks a second, about seven tenths
  of the 4.3 you walk in the world, so a journey never takes longer than walking it yourself; an expedition's
  `explorers.WALK` is slower, laden and scouting; `routes.walk_time` weighs the ground and the climbing) times the
  slowest companion's factor (the old, children, the exhausted, someone dragged on a chain); a
  following mount of your own (a tamed horse or camel) gives `RIDE_K` when nobody walks beside you.
* **The days** (`schedule`): as an expedition lays them out - a rest of `REST_FOR` every `REST_EVERY` of walking, a
  camp from dusk to dawn unless less than `PRESS_ON` of the way is left (then they press on in the dark); a departure in
  the last half hour before dawn sets off in the twilight. The plan's `dur` is the clock time from departure to arrival.
* **Who comes along** (`companions`): the party (not those told to wait), the person on the collar chain (within its
  reach), following pets. Party members out of the world turn up where you arrive.
* **A forecast** (`_forecast`): a dry run of the road on copies of the travellers' bodies and packs, with today's
  weather - how hungry, thirsty and tired you will be, what you will eat.
* **Refusals** (`refusal`): dead, asleep or seated, swimming, in mid-air or on a ladder, a hostile creature within 16
  blocks, someone pursuing or fighting the player within 40 (a guard), a guard watching while a fine is unpaid,
  bleeding, shut in with no way out on foot (a flood fill like the one people use to find they are held - doors open,
  locked ones too, since the player can unlock them), a journey the forecast says you would not survive, a town not yet
  visited, the town you are in, already on the road.

### The journey (`Travel.start` -> `_depart` -> `transit_step`)

Departure happens at once: everyone else in the world is released to the background (`NPCManager.release`),
expeditions in the world go back to their abstract journey (`Explorers._dematerialize`) and the wild groups about fold
away (`CreatureManager._fold`), all stamped with the hour of departure; the destination's chunks are requested.

From then on `Session._tick` hands each tick to `Travel.transit_step` after draining the inbox and the chunk queue - the
clock does not tick, nothing else steps, and only `join`, `close`, `party_view` and `travel` messages are handled (a
second `travel` is refused; positions sent by the browser are ignored). `transit_step` runs the journey generator
(`_journey`) within `TICK_BUDGET`; phases wait for the workers by yielding `"wait"`:

1. **The road** (`_road`): the clock runs from departure to arrival in at most `MAX_SLICES` slices; for each slice the
   clock is set to its end, `Weather.update` is run over it (over several slices at once in a vast world, where one
   update costs more: the weather's catch-up keeps within `WEATHER_BUDGET`), and the travellers' bodies live through it (`_live`:
   `Body.tick` in `BODY_STEP` steps, exertion by what the schedule has them doing, the weather where they are on the
   route, asleep by a fire at camp, `blanket` with a bedroll). They drink at streams and town wells on the way, eat
   and drink from their packs, and the party shares the player's pack when theirs runs out; companions' needs, intents
   and feelings move on; those waiting in a town drink at its wells and buy meals. God mode, creative mode, food
   switched off and paused meters hold as they do at home. The road takes `ROAD_REAL` real seconds at least so the
   browser can show it. At the end the clock is exactly `t0 + dur`.
2. **The world** (`_world`): town development (`pop * 0.002 * dt * (0.5 + happiness)`, as `TownRegistry.step` adds
   it) and each town's next project (not in the dormant towns of the largest worlds: they sleep through it, see
   worldgen.md); the markets (`_markets`: they settle, up to `MARKET_STEPS` trading sessions, a
   dividend for every midnight passed, stale shops restocked); items on the ground age by the journey (and go after
   1800 s, as always); `Interact._grow_step` (crops and saplings in loaded chunks; the rest catch up when loaded); every
   wild region's `_region_update` (breeding, recovery, seasons) and the young's growth; every expedition out of the
   world runs `_advance_bg` to the hour of arrival.
3. **The people where you arrive** (`_people`): towns within reach of the arrival point are caught up by the
   background simulation (`NPCManager.bg_dispatch`) and their results merged (`bg_collect`) before anyone there is
   woken (at most `PEOPLE_WAIT` real seconds); other towns catch up in the background's usual rotation.
4. **Arrival** (`_arrive`): once the chunks within `ARRIVE_R` are generated (at most `CHUNK_WAIT`), `_find_spot` finds a
   place to stand - beside the bed (`_beside_bed`), at the waypoint (`Session._waypoint_stand`), or the open street or
   square cell nearest the centre (`_open_cell`). Streets are laid at the town plan's height, so `_stand_cell` looks at
   street level (feet at `plan["y"] + 1`) and never up on a roof or on the eaves that overhang a street; where the land
   covers a street (it happens on hillsides in generation-2 towns), the natural ground on top will do, scored
   `OFF_STREET` worse. Never inside a building's footprint; `_cell_ok` refuses water, lava, leaves, furniture,
   fountains, stations and anyone's place; and of the best `WALK_CHECKS` candidates the first one someone could walk
   away from is taken (`_walk_away`: the flood fill of the shut-in check - no pits in front of a door, no closed yards,
   no roofs). The party, the person on the chain and the pets are set down beside the player (`_place_companions`), and
   the browser gets `correct`, `travel` (`arrive`, with the summary), `hud` (the new clock, sky and season) and `inv`.

A save while on the road (`Session._save_locked`) calls `finish_now`, which runs the rest of the journey at once,
waiting for the workers a little.

### The background simulation over long gaps

`NPCManager.bg_dispatch(t)` sends a town's background life since `bg_t` to a worker - at most `BG_SPAN` (two game
days, `background.simulate_town`'s limit) at a time, with the job's hour and day taken at the end of that span; the next
job continues from there. A long journey, a long sleep or the clock set forward is caught up piece by piece instead of
the rest being lost. When the gap is shorter than `BG_SPAN` (normal play) nothing changes.

### Explorers on the map (`GET /api/explorers/away`)

`Travel.explorers_away()` lists every expedition, outing and work party away from home (`ex["away"]` and a state in
`explorers.AWAY`): leader, members, size, state, out or back, home town, position (the leader's live position when the
party is in the world), where it is headed (the goal's position unless it is a hidden town not yet found), the
direction of the next waypoint, days out and finds. The map polls it every 1.5 s while open.

## How to extend it

1. **A subsystem that keeps time by its own timer** (real `dt` times `clock.scale`, like `Weather.step` or
   `TownRegistry.step`) does not see a jump of the clock by itself: give it a catch-up in `Travel._world` (or `_road`
   if it should follow the clock slice by slice) and check it in `tests/test_fast_travel.py`. Subsystems that compare
   `clock.t` with stamps they keep (the background simulation, expeditions, crops, corpses, shop restocks) catch up on
   their own, but anything the player could see on arrival should be caught up in the journey, not later.
2. **A new refusal**: add it to `Travel.refusal` with words the player understands, and a check in the test.
3. **A new kind of arrival point**: return it from `arrival_target` (with a `label`) and handle it in `_find_spot`.
4. **A new pace** (a cart, a boat along rivers): adjust `_pace` / `_compute`; keep `schedule` the one place that turns
   walking time into clock time.
5. Run `tests/test_fast_travel.py`, then `tests/test_persistence.py`, `tests/test_explorers.py` and
   `tests/test_npc_life.py`.

## Pitfalls

* Never move the clock and leave the work to the subsystems' next steps: an expedition dematerialized after the jump
  would be stamped with the arrival hour and lose the journey's hours. Departure stamps everything first.
* Keep the generator phases short between yields; anything that might wait on a worker yields `"wait"` and has a real
  time limit (and honours `job["hurry"]`, set by `finish_now`).
* A path block is 15/16 high: the feet cell of someone standing on it is `floor(y + 0.1)`, not `floor(y + 0.05)`.
* The highest standable cell of a column in a town is often a roof: search at street level first, and check that the
  spot leads somewhere (`_walk_away`).
* The arrival spot must be searched only after the chunks there are loaded; `_fallback_spot` is a last resort.
