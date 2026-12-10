# Explorers, long journeys and seeing the land

People who go far: explorers of the town's lodge after a rumour, a curious soul walking to a ruin they saw on the
skyline, miners off to a seam the guild found. Three parts work together: a route planner that reads the world map
(no chunks needed), the eyes that see landmarks far off and ore and caves close by, and the explorers' guilds with
their expeditions - in the world near the player, abstract everywhere else. Generation-2 worlds only (the
subsystem stays idle in version-1 worlds).

Files: `sentient/ai/routes.py` (route planner), `sentient/ai/landscape.py` (terrain perception),
`sentient/ai/journey.py` (the actions people perform and their brain candidates), `sentient/sim/explorers.py` (the
session subsystem), `web/js/explorers_debug.js` (the F10 overlay), `tests/test_explorers.py`.

## Routes over the land (`ai/routes.py`)

`LandMap(wm)` (shared per world map: `routes.landmap(wm)`) reads the map in 16-block cells: the map's own height
and biome grid where it has one of that size (exact `WorldMap.column` values at the cell centres), cached
`WorldMap.column` samples where it has not (worlds over 4096 blocks, whose grid is 32 blocks: `LandMap.g_cell` and
`LandMap.g_N` describe the map's grid whatever its size). A `WorldMap.column` call costs about 90 µs, so it is used
only where needed: off-grid samples, a cliff check between two cells, bridge decks. In an 8192-block world 40 routes
between neighbouring towns take about half a second in all (the slowest 0.09 s).

* `LandMap.info(cell)`: height, land / river-or-lake / sea, how hard the ground is to walk (`FACTOR` by biome: 1.0
  grassland ... 1.7 dense forest, 2.0 swamp, 2.4 snowy peaks; 0.55 on a road, 0.75 in a town), road, town.
* `LandMap.edge(a, b)`: the step between neighbouring cells - distance x the ground, plus climbing (up costs more than
  down, steep more than gentle); `None` for a cliff (a sheer step a midpoint sample confirms), water, a corner cut
  across water, or a river with no way over. Rivers are crossed on a bridge (`LandMap.bridges()`: every place a road
  crosses a river, found geometrically; the deck's two ends become waypoints flagged `bridge`), inside a town (the
  town fills the river in its core), or at a calm, narrow ford (`FORD_W`, flagged `ford`).
* `RouteSearch(lm, start, goal, ...)`: A* that runs a little at a time (`step(budget)`, like `nav.PathSearch`), with a
  trail field (`trail(x, z)`, `trail_mode` "follow" or "avoid") and cells walkers found blocked (`LandMap.block`).
  `plan_route()` runs one at once and caches it; `walk_time()` estimates game seconds over the terrain.

A route is `{"pts": [[x, y, z, flag], ...], "len", "cost", "partial", "crossings"}`: legs of up to ~34 blocks, short
enough for the local planner.

## Seeing the land (`ai/landscape.py`)

* Far: `landmarks(sess)` (towns, hidden towns, ruins, ancient sites, high peaks from the grid, lakes, river points)
  and `survey(sess, x, z, ...)`: the ones in sight, by a line of sight over the map's heights (`ground()` interpolates
  the map's height grid at whatever cell size it has; `line_of_sight`) within a range that shrinks at night (lit towns
  stay visible). `resource_regions()` reads timber, ore, gems and fertile land off the map (5x5 grid-cell
  neighbourhoods of one class, in sight).
* Near (loaded chunks): `scan_blocks()` - ore with air beside it in a cliff face (seen when an open face turned toward
  the eye is in plain sight), cave mouths, water - every hit checked with `perception.raycast_visibility`; each look
  sweeps the next slice of a fixed shuffled list of columns.
* `observe(mgr, n, now)` turns percepts into memories (`landmark`, `noticed`), places (`water`, `ore`, `cave`) and
  intentions: `landmark` (curious people; sim/explorers.py turns it into an outing, explorers bring it to the guild as
  a lead), `gather` (miners; `journey.GatherAt` digs the very block out), `visit` (a cave mouth nearby). The explorers
  subsystem runs it round-robin for active people, about every ten seconds each (~0.3 ms a look).

## The explorer's calling and expeditions (`sim/explorers.py`)

* Genesis: `Explorers.enlist_town(t, created)` (called from `NPCManager._populate_town`) gives the calling to the best
  suited adults (`aptitude`: adventurous, curious, brave, outdoorsy; the lodge's cartographers first): 2-4 in a village,
  4-6 in a town, about ten in a city, at most one in a hamlet, none among the hidden peoples. The record gets
  `calling: "explorer"` and the `explorer` tag; the guild (`guilds[tid]`) keeps the roster, the lodge, what it knows
  (`known`), leads, how far it has explored in each of eight directions, its reports and history. Worlds without
  `explorers.json` take the calling up from the index on the first step (`_late_genesis`).
* Planning (`_plan`, every few seconds, a few guilds at a time): when a guild is due (`next_t`, every two to four and
  a half game days: explorers are home about half the time), in the morning, and the world-wide pace allows (a few of
  the guilds' own launches per game hour, so a long jump of the clock does not send every guild out at once),
  `launch()` forms an expedition: the goal (`goals()`: the town's rumours from history2, leads,
  or the least explored direction with the faintest trail), the leader, recruits (`willing()`: liking and trust for
  the leader, curiosity, adventure, free time, no small children; fellow explorers first), supplies (`plan_supplies`:
  rations, water, bedrolls, torches and bandages from the route's walking time out and back, days and nights).
* States: `preparing` (the leader packs from the lodge's supply chests - `PrepareSupplies` - then asks people in person -
  `Recruit`; the rest is bought at the lodge and the shops, `gather_supplies`; after three game hours they buy what
  they could not pack, or after half an hour when nobody is near) -> `departing` (`Muster` at the lodge
  door) -> `travelling` -> `resting` (every ~2.6 game hours) -> `camping` (from dusk to dawn) -> `exploring` the goal
  (or `working` it for a work party) -> `returning` -> `reporting` (the leader at the lodge's table, `Report`) -> done.
  From setting off until they are home the expedition owns its people (`index[nid]["exp"]`): the town's background
  life (`NPCManager._bg_job` / `_merge_bg`) and the activation pass leave them alone.
* Nobody near (`_advance_bg`): along the route at the speed the land allows (`WALK` x `LandMap.speed_at`, the slowest
  member's pace), camping at night, eating and drinking from the packs (needs in the index), filling flasks at
  streams, turning back when supplies run out, looking over the land from the map every `SURVEY_EVERY` blocks.
* Near the player (`materialize`, within `MAT_R`; also when fast travel in creative mode takes the player to them):
  the members are activated where the expedition is, each once, on the ground itself (`_stand_spot` ->
  `nav.nearest_ground`: the nearest place with the land or a road underfoot - never the leaves or the trunk of a tree,
  water or lava, whatever the top of the column is - nothing built overhead, outside every building, not a pit, nobody
  else there; level with the height the route gives, searched ring by ring out to 8 blocks, then 16; with no ground
  that near - out in a ford - they come in a moment later, `MAT_RETRY`, as they walk on; `NPCManager.activate(...,
  ground=True)` never moves them off it onto leaves). The packs are shared into their pockets (items tagged `xp`), the
  camp set up if they are camping (where the leader stands, never on leaves or a log, the fire never where someone
  stands), and the next waypoint is the end of the leg of the route they stand on (`_resync_route`: never one behind
  them); they walk the route (`journey.Trek`: the leader waypoint to waypoint with the local planner - each waypoint's
  target on the ground, `journey._cell` - asking for the chunks ahead - `request_ahead` - and replanning when blocked;
  the others follow, and catch up out of sight on the ground beside the leader), build a cairn every `CAIRN_EVERY`
  blocks, place a real campfire and bedrolls at dusk (`place_camp`) and sleep there (`CampOut`: kneeling two steps
  from the fire, sleeping on the half of the bedroll nearer to it - inside its light, which the things of the night
  keep away from in `sim/creatures.py`, as `perception.light_at` measures it: lights an even number of steps away;
  never in a building beside a camp at a town's edge), pack up at dawn (`break_camp`; blocks in unloaded chunks are
  cleared when they load). When the leader goes out of the world the expedition goes back to the abstract journey, and
  what they carried returns to the packs (`_dematerialize`).
* Discoveries (`survey_from`, `note`, `add_discovery`; active members' own eyes too): ancient sites, other peoples'
  towns, hidden towns, resource regions - and a high peak reached (a lead after a peak an explorer saw: `_goal_done`
  makes it a discovery of kind `landmark`, so the guild knows it on their return and stops going after it). Whoever
  carries a pocket telephone (town tech >= `PHONE_TECH`) calls home at once (`call_home`); otherwise the town learns
  only on their return (`report`).
* `deliver()` - knowledge reaching the town, once: what the guild already knows (another party of the town brought it
  home first) is not told again. The guild's `known`, the chronicle (`hist.log`), the news
  (`director.post`), `Session.discover_town` for a hidden town, and follow-ups: `work_order` (town state
  `work_orders`; `_work_parties` sends the town's miners, lumberjacks, farmers out to work the site), `plan_road`
  (town state `road_plans`, built by the town's builders over time, laid as path blocks in loaded chunks and replayed
  when chunks load: `_build_roads`, `lay_road`, `_on_chunk`), `_contact` with a people met for the first time (envoys,
  a trade route in `hist.trade_routes`, or a raid on the town the director carries out - `Director.spawn_raid` - and a
  muster against them).
* Outings (`_outings`): curious townsfolk with a strong `landmark` intention go and look (a small expedition of kind
  `outing`); work parties are kind `work`.
* The trail field: 16-block cells, `deposit` as expeditions pass, half-life `TRAIL_HALF` (six game days); routes to
  known places follow it, surveys avoid it.
* The clock turned back (the `/time` command, the admin bar's hour): `_sync_clock` notices and `_clock_set_back` moves
  every time stamp back with it - the expeditions', the guilds' plans, the trail, raids, the work orders' next parties,
  the cells walkers found blocked (`LandMap.blocked`) and each person's next look over the land (`next_land`; a look
  waiting longer than `LOOK_GAP` allows is taken at once, whatever moved the clock).

## Debug and HTTP

* F10 overlay: `Explorers.debug_view(n)` adds `xs` (state), `xr` (route ahead), `xg` (goal), `xc` (camp), `xd` (recent
  finds; dim until the town has heard), `xt` (trail cells), `xu` (packs) to an NPC's `dbg`; `explorers_debug.js` draws
  them (violet dashed route, gold beacon over the goal, rose ring round the camp, diamonds over finds, teal squares for
  the trail) and adds an `EXPEDITION ...` line to the readout. These objects carry `userData.keepInShots`.
* `GET /api/explorers` (guilds, expeditions, roads), `GET /api/explorers/exp?id=e3`.
* `GET /api/explorers/away` (`sim/travel.py` `Travel.explorers_away`): every party away from home, in the world or far
  away - leader, members, state, out or back, position, where it is headed - for the live icons on the world map
  (client.md).
* `{"t": "explorers_admin", "op": "launch", "ahead": 15, "state": "camping"}` sends the nearest guild out in front of
  the player (tests and screenshots; `tools/shots.mjs` can send it with a shot's `"send"` list).

## Saving

`explorers.json`: guilds, expeditions (route, packs, findings, camp), the trail field, camp blocks still to clear,
pending raids. Records: `calling`, `exp` (while out); the index keeps `exp` and `calling`. Work orders and road plans
live in the town state (`towns/<tid>.json`). Everything has defaults: older worlds load with no expeditions and take
the calling up from the index (people already called keep it); a damaged `explorers.json` is set aside the same way
rather than failing the load.

An expedition saved while its people were in the world comes back out of it (`restore` -> `_packs_back`): what they
carried of the packs goes from their records back into its supplies, and its journey takes up from the hour of the save
(`t_last`, kept current while they walk in the world) - so far from the player it eats from its packs, near the player it
comes into the world again and shares them out once more.

## How to extend it

1. A new kind of goal: add it in `Explorers.goals()` (score it against the others), give `_ensure_route` its `near`,
   and decide in `_arrive` what happens there.
2. A new kind of discovery: return it from `survey_from` (or `_look_over_land`), handle it in `deliver()`.
3. A new follow-up: hang it on `deliver()`; store anything construction or other systems should read in the town
   state with a new key (old saves simply lack it).
4. A new expedition action: subclass `actions.Action` in `ai/journey.py` with `@register`, offer it in
   `journey.candidates` for the state, keep its group one of `brain.GROUPS`.
5. Run `tests/test_explorers.py`, then `tests/test_npc_life.py` and `tests/test_persistence.py`.

## Pitfalls

* `WorldMap.column` is slow (~90 µs): never call it per block in a loop; go through `LandMap` (cached) or the grid.
* People out on an expedition still have every need: the expedition actions outrank town errands but not hunger,
  thirst, emergencies or shame; town errands far out of reach are damped, not removed.
* Never activate a member who is in the player's capsule, held, or in the party: they leave the expedition.
* Everything that places blocks (camps, cairns, roads) does it only in loaded chunks and only on natural ground,
  never inside a building's footprint.
