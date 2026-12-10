# Navigation

File: `sentient/ai/nav.py`. Used by NPC actions (`Action.go` / `Action.move` in `ai/actions.py`) and tested by
`tests/walkcheck.py` (via `tests/test_buildings.py`).

## Walkable cells

A *feet cell* `(x, y, z)` is where a body's feet are. `node_ok(world, x, y, z)` returns `(surface, headroom)`
if a person can stand (headroom >= 1.8) or duck (>= 1.45) there, else None:

* `surface` - the walking height: the top of a low block in the cell (slab, carpet, low furniture top up to
  0.6), or the top of the block below (at least 0.85 high). Nobody stands on fences, walls or gates (1.5 high).
* `headroom` - free height above the surface (`block_boxes` of everything above).

Results are cached per chunk in `world.nav_cache` and invalidated precisely when blocks change
(`World.nav_invalidate_block`).

`nearest_standable(world, x, y, z, radius)` is the nearest cell to stand in (three blocks up or down at most). A tree's
crown is standable - leaves are full blocks - and the top of a column (`World.surface_y`) is often one, so where people
are set down or sent out in the wild the ground itself is asked for:

* `on_ground(world, x, y, z)` - what the feet stand on: 2 the land or a road, 1 something built, 0 not the ground at
  all (the leaves or trunk of a tree, a cactus, a pole, water, lava; snow on a crown is still the crown).
  `nearest_standable(..., ground=True)`, `NPCManager.activate(..., ground=True)` and `teleport_near(..., ground=True)`
  pass over cells that are 0.
* `nearest_ground(world, x, z, y_ref, radius, free)` - the nearest place to stand on the ground about a column, looking
  down through the trees: on the ground, nothing built or water overhead (`open_above`), a way to walk off
  (`walks_off`: not a pit or a pillar top), built floors only when nothing better is near, the height `y_ref` (a
  route's, the map's) choosing between a ledge and the ground under it; ring by ring, stopping once no farther ring can
  do better (well under a millisecond; a few over open water at radius 16). Expeditions coming into the world and their
  waypoints use it (explorers.md).

## Moves (`PathSearch`)

From a cell to its 8 neighbours at the same level, one up, or one to three down:

* up 0.6 or less: a step; up to one block: stairs in their climbing direction, or a **hop** onto a plain block
  (terrain, a raised floor - never furniture, beds, chests or the side of a staircase), which costs a little
  more so stairs and ramps are preferred;
* down: allowed only if the neighbour column is open all the way from the landing to head height (no dropping
  through floors or tables); more than 1.2 down is a `drop`;
* diagonals only on the level and only if both sides are open; doors cost extra and are flagged `door`;
  low ceilings are flagged `duck`; water `swim`; ladders `ladder`.

Ladders and the builders' scaffolding (`B.CLIMB`; scaffolding is not solid on the server) are climbed straight up
and down their column, one cell past the top. From a ladder node the next move may be up onto a ledge of any shape
(they climb over: the side of a roof's stairs too), a level step, or a step down - never a drop: nobody lets go
of a ladder above the ground. From somewhere to stand, anyone may take hold of scaffolding or a ladder beside them,
level with their feet or a step down, at any height of the column (`scaffold_at`: off a roof onto a column - its top or
a section part-way up; never a vine), so a roof reached from a column is never a dead end. A ladder is got on and off
only from its open side or along it, never across its back (`ladder_back`, `enterable`): its panel faces one way and
stands in the way of a body crossing it - at its foot too, where the search never steps off it through the panel. The cost function applies to
ladder moves too: `NPCManager.path_cost` keeps everyone who is not at work on a site (no `n.d["bld"]`) off scaffolding
above where they stand - they may climb down it, never up - and keeps a builder out of the places inside their building
that the rest of it will close over (`closed_over`, unless they are in one already: then any way out will do; see
building.md).
A search that starts on a ladder or scaffolding marks its first node `ladder`.

The heuristic is slightly greedy (x1.25) so searches stay small. A search runs a few hundred nodes per tick
(`step(budget)`); all NPCs share `PATH_BUDGET` nodes per tick (`NPCManager.path_budget`). The budget counts nodes,
so what a node costs is what a tick costs: `step` reads `node_ok`'s per-chunk cache (`World.nav_cache`) directly, one
lookup per neighbouring column, and falls through to `node_ok` only on a miss (the same answers). A failed search gives
the partial path to the closest reachable cell. If the person stands in a cell shared with a thin post
(a fence by a balcony edge) the search starts beside it.

## Following a path (`Mover`)

`Mover.step(entity, world, dt, on_door)` walks waypoint to waypoint with `move_entity` physics: it opens
doors ahead (and the one it stands in), closes them behind (never on someone in the doorway -
`nav.door_occupied` is set by the NPC manager), walks through the free side of an open doorway, ducks under
low ceilings, climbs ladders, swims, and hops (`HOP_V` 8.1 m/s, ~1.25 blocks) onto ledges. No progress for a while
means `stuck`; actions then re-plan a few times before giving up.

Bodies moved by something other than a path (a person dragged on the collar's chain, `actions.Leashed`) use two
helpers: `ledge_ahead(world, pos, dx, dz)` - a step up just ahead of more than `STEP` and at most a block, with room
to stand on it and headroom for the hop (the same ledges the planner hops: plain blocks, never furniture or a fence
or wall top) - and
`segment_clear(world, a, b)`, which walks the voxels on a straight line (and the ones below them, for the 1.5-high
fences and walls) and tests their collision boxes exactly: a chain pulled taut runs straight only if it is true.
A hop of less than `HOP_V` falls short of a full block (`move_entity` only steps up 0.6 on the ground).

Stepping off a ladder or scaffolding, a body holds on (`holding_on`: in a climbable cell or right above the top of
one, nothing under its feet; or just come off a `ladder` waypoint and not yet `standing`): no gravity, it climbs to
the next waypoint's height and steps across onto the ledge, instead of sliding down the rungs. The NPC manager
does not count climbing down as a fall (`NPCManager._track_fall`: `fall_start` is cleared while someone clings or is in
a climbable cell, whatever they are doing and whatever `on_ground` last said - the Mover's ladder moves never touch it),
and `society.separate` never shoves anyone holding on.

## Locked doors

Door meta bit 5 (`blocks.DOOR_LOCKED`, 32) on both halves locks a door (bit 3 is the hinge side - the client's
`shapes.js` uses it). The player toggles it with crouch + use (`Interact._lock_door`, which shuts the door
first and does a double door's partner too); a locked door won't open for the player until unlocked.
`PathSearch` treats a locked door cell as a wall unless the cost function carries a key that opens it
(`cost_fn.keys(x, y, z)` - `NPCManager.path_cost` attaches `has_key`: the person's own home's and workplace's
doors). The `Mover` lets a key holder through (unlocks, opens, and locks again behind them via `relock`); for
anyone else a door locked since the way was planned stops them at once (`locked`, `"stuck"`) and
`nav.door_rattled` tells the NPC manager (a rattling handle others can hear; the situation is looked at
again). Locks and block changes by the player, NPCs or builders invalidate enclosure checks near them (see
npc-mind.md, "Situation and captivity").

## Adding a block shape

1. `sentient/world/blocks.py`: `collision_boxes(bid, meta, neighbor)` for the new shape, and `top_height` if
   people stand on it.
2. `web/js/shapes.js`: the same boxes for the browser (the player's collision and the mesh).
3. Run `tests/test_collision.py` (client and server must agree) and `tests/test_buildings.py` (buildings
   that use it stay walkable).
4. If it is furniture people use, give the block a `furniture` kind and add anchors in the builders (see
   content.md) so NPCs can find a place to stand beside it.

## Furniture anchors follow the world

Buildings list their furniture as anchors (`{"k": "bed", "p": head, "ft": foot, "s": stand, "f": facing}`,
seats, wardrobes, stoves, taps...). They are kept true to the world, live:

* `TownRegistry.on_block_placed` / `on_block_broken` add or remove an anchor when furniture is put into or
  taken out of a building (`FURN_ANCHOR` maps a block's `furniture` kind to an anchor kind; beds record head
  and foot) and call `NPCManager.furniture_changed`: whoever was using it stops (a sleeper wakes), memories
  of that spot are corrected, and residents re-check their bed at once.
* `TownRegistry.anchor_ok(a)` checks that the block an anchor stands for is still there (`ANCHOR_FURN`).
  `AtAnchor` actions check it when they start, every 1.5 s on the way and on arrival; if it is gone they ask
  `relocate()` - `Sleep` takes whatever bed the house has now (`NPCManager.my_bed`: their own, else a free
  one, else one to share) - or give up, and the stale anchor is dropped (`anchor_gone`).

When you add a furniture kind that NPCs should use, add it to both tables in `sim/towns.py`.

From a roof or a floor, the path search steps sideways onto a scaffolding section at any height of its column (and climbs
down), and onto a ladder's rung from its open side or along it - never across its back: a ladder's panel faces one way and
a body coming across onto its back can't take hold, nor step off it that way at its foot (the panel is in the way, the Mover
would be stuck); a ladder whose top is level with the floor is walked onto as before.
