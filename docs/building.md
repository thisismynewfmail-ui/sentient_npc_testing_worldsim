# Building: how towns decide, design and raise new buildings

Towns grow by building. The town decides what it needs, a design is chosen to fit the street and the purse, and the
townspeople put it up block by block: claiming stretches of the work, fetching materials from the site's depot,
standing where they can reach, putting up scaffolding where they cannot, and making do when a material runs out.
The same project goes on in the background when nobody is near, and every step survives a save.

## Files

| File | What it holds |
|------|---------------|
| `sentient/ai/buildmind.py` | The guild's mind: materials (`material_of`, `bill`, `substitute`), the PlannerNet and StyleNet, `design()`, reach (`eye_dist`, `clear_line`, `can_reach`, `work_spots`), scaffolding (`scaffold_column`, `ground_ok`), the fallbacks' reach (`REACH_POLE`, `REACH_ANY`, `SITE_R`), additions, `why_joined` |
| `sentient/sim/towns.py` | Projects: `_maybe_start_project`, `_start_addition`, `order_of`, `claim_slice`/`renew_claim`/`release_slice`, `_unstick_front`, `place_index`, `_materials` (waiting and substitution), `satisfied`, `dig_through`, `project_tops`/`closed_over`, `_site_shape` (perches, the attic and the blocks that seal it), `depot`, `put_scaffold`, `scaffold_columns`, `_clear_site`/`_clearing_step` (taking the site down, never from under anybody), `_set_down`, `apply_constructions` (chunks arriving: progress made meanwhile, buildings finished while a saved chunk was away - `_replay_later` - and site work left for them; `_tell` sends what it lays to the browsers), `advance_project` (background), `_complete`, `_word_signs`, `upgrade_cost`/`upgrade_station`; persistence of the planner and styles in `towns/buildmind.json` |
| `sentient/ai/actions.py` | `Build` (the builder's state machine) and `UpgradeStation` |
| `sentient/ai/brain.py` | When someone answers the call (`swarm_project`) and when an owner improves their profession block |
| `sentient/sim/npcs.py` | The builder's questions to the world (`build_claim`, `build_spot`, `build_in_reach`, `build_scaffold_plan`, `build_in_the_way`, `build_step_aside`, `build_place`, `build_settle`, `build_renew`, ...), `occupies` (`living=True` for construction) and `move_dead_from`, the fall tracker `_track_fall`, the F10 debug payload `_build_view`, owners wording their shop signs (`word_sign`) |
| `sentient/build/blueprint.py` | `Blueprint.ordered(order)`: the construction order - "storey" for generation 2, "phase" for projects begun before it (`mark_was`); `substitutes`/`substituted`: the crew's substitutes, followed to the end |
| `web/js/debug.js` | The F10 overlay: ghost outlines of the next blocks, the work spot, lines to the crew and the depot, the BUILD readout |

## How it works

### Deciding what to build

Every few seconds `TownRegistry.step` adds development to each town from its people's work. When a town has enough,
`_maybe_start_project` asks the **PlannerNet** (12 inputs: homeless share, people, wealth, technology, happiness,
food/wood/stone shares of the stock, missing stores, stores, size, treasury) to choose among what is possible:
a house, a store (the one the town's demand wants and lacks), a workshop, a field, a civic building, or an
addition to a standing building (a lamp by the door, a bench, flowers under the windows; only where the player can
see it happen). The planner's scores are rule priors plus a learned correction; when a building is finished,
`_planner_learn` pulls the chosen kind's score toward what the building did for the town (a home for people who
had none, a store the town lacked). The decision and the scores go to `build_log` (shown in the F7 diagnostics).

### Choosing a design

The lot is picked by district (stores on commercial streets, homes on residential ones), the tier by the lot and
the purse (poor towns build one tier lower). `buildmind.design()` varies the culture's prefab spec (roof, windows,
tier, storeys) and keeps the variant with the best `0.45 x beauty + 0.35 x fit + 0.2 x budget`: beauty from the
aesthetics critic, fit from the town's **StyleNet** (trained on the town's standing buildings by culture and
district, so a poor quarter gets the plain designs its neighbours have), budget from the bill of materials against
what the town can afford.

### The construction order

Generation-2 blueprints carry `meta["order"] = "storey"`. `Blueprint.ordered()` then gives:

1. stage 0, clearing the site, from the top down (dug, not tunnelled);
2. stage 1, the structure layer by layer: footings, the floor slab, the walls, the stairs to the next storey
   (stairs are structure, `PH_WALL`, so builders can climb to the work above), openings;
3. stage 2, the roof;
4. stage 3, interiors and furniture.

Within every layer `_supported` lays a block only once it touches something already there (the ground, the layer
below, a neighbour laid before it; roof courses rest on the course below along an edge), so nothing hangs in the
air while the building goes up. Version-1 blueprints keep their phase order: old saves replay unchanged.

A project's `progress` is a prefix of the order it began in, so every project records it (`proj["order"]`, also in the
chunk generator's override, which `terrain._stamp` and `apply_constructions` follow). A generation-2 project saved before
the storey order existed has none: `order_of` finds it by its progress without an `"ahead"` list (every version since
writes one whenever a block is laid) and gives it `"phase"`, and `Blueprint.ordered("phase")` gives that phase order
exactly as it was then - the stairs, which the storey order moved into `PH_WALL`, back among the interiors
(`Blueprint.mark_was`, recorded by `house_engine._plan_stairs`). Loading an old save fills `proj["order"]` in.

### Raising it (the `Build` action)

A builder:

1. **claims a stretch** of the order (`SLICE` = 12 blocks nobody else holds). Getting on with it - a block laid, a
   section of scaffolding put up, materials brought - renews the claim (`renew_claim`); a claim not renewed for
   `CLAIM_TTL` = 120 s is freed for others, and a builder who finds their stretch handed on takes a new one. A builder
   who stops (to eat, to sleep, for a break) releases it (`Build.stop`);
2. **ticks off** blocks that are already as designed (`build_settle`: empty air to clear, the block itself or the
   crew's substitute for it) without spending time - `place_index` looks at the world before it asks the stock, so
   such a block is never charged for, waited for or torn out for a substitute;
3. **fetches materials** from the depot (a crate put in the front yard when work begins, never into anybody standing
   there) when they carry none: `CARRY` blocks' worth per trip;
4. **finds a spot** (`build_spot`): standable, or a section of scaffolding to cling to; within arm's reach
   (`REACH` = 4.5 from the eyes to the block's middle) with a clear line to the block (`clear_line`: the middle or
   any face of the block, never through a solid block - except the old ground or rubble that their own design
   replaces, which they dig through, `dig_through`); never where the building's own blocks will go, feet or head;
   never up inside the building where the rest of it will close over them (`closed_over`: within the walls, on a
   block that is no floor, with more of the design to come above - the attic floor inside a roof going up, from which
   there is no way down once it is finished; their paths never lead there either, nor does the safety net that frees
   a body stuck in blocks, `NPCManager._free_place`); not where someone else stands; spots that turned out to have
   no way to them are remembered and not tried again;
5. **puts up scaffolding** when no spot reaches: a column outside the footprint, standing on the ground where a
   builder can walk into its foot (`ground_ok`: not on the depot crate, a fence, a bench or a step; never in water;
   a layer of snow or fallen leaves is replaced), as high as needed (`scaffold_column`), a section at a time,
   climbing what is up to reach the next; up there they hold on (`npc.clinging`; the NPC manager skips gravity for
   them, and anyone on a ladder or scaffolding otherwise climbs down instead of falling). Climbing down is not
   falling (the fall that hurts starts where someone lets go), and nobody lets go of a column above the ground: they
   climb down to the bottom. From the top of a column a builder steps onto the roof courses already laid and walks
   up them to the inner courses, and back onto a column to climb down (see navigation.md); everyone else only ever
   climbs down scaffolding (`path_cost`), so nobody follows a builder up;
6. **lays** the block (`build_place` -> `place_index`): never into anybody living (the player included: `_body_in`,
   `occupies(living=True)`); the dead lying there are moved aside (`move_dead_from`), never walled in, and hold nobody
   up; the block goes in with what the design keeps in it - a sign's words, a chest (`_bp_tile`), as the chunk
   generator writes it - so a building raised by its crew is the same as one generated; the material comes out of the
   town's stock; every block leaves a `build` signal on the swarm field where they work.

Someone standing where the next blocks go steps aside (`build_in_the_way`: their feet or head in a block still to go,
or up where the building will close over them; a crewmate whose block they hold up asks them, `nudge`, and says which
block). `build_step_aside` picks a cell from whose middle their body is clear of that block - never the cell they stand
in while they are in the way from there - and on arrival they settle in its middle (the Mover stops up to 0.35 short).

A block nobody can get near is counted (`proj["hard"]`): after `HARD_POLE` tries it may be laid from further off
(`REACH_POLE`, a long pole), after `HARD_ANY` any way at all (a rope and pulley, a long ladder) - from the site,
within `REACH_ANY` = 12 of it, never from afar - so a site never stalls; a builder whose body is in the block's own
space walks on to their spot first (and steps aside) rather than stopping where they are. Tries of a builder who never
got near the site (`SITE_R`: a locked door or a pocket in a hillside on the way) are not counted against the block; such
a builder gives the work up for others. When the first block not laid (the front: progress is a prefix) has not moved
for 150 s while a crew is at work on the site - fresh claims, not stale ones - `_unstick_front` lets the next four be
laid any way at all.

### Materials, waiting and making do

`_materials` takes the block's material from the stock. When it is missing, the crew waits - every material on its
own clock (`proj["waits"]`, so two short at once never restart each other's wait; `proj["wait"]` says what the latest
builder waits for). Once a material has been missing longer than the crew's **patience** (150 clock seconds, scaled by
the tags of the people holding claims: patient and stubborn wait longer, impulsive and practical less) they use an
alternative the culture accepts (`substitute`: planks of the culture's wood for stone, a window frame for glass, a
lantern for an LED light, a straw bed for a cloth one...) for the rest of the building - its other blocks of that
material too, at once, while it stays short. Doors and furniture wait for the real thing. Substitutes are written to the
town override (`subst`), so the chunk generator and `apply_constructions` build with them too, and the town's history
remembers it. A substitute that runs out in its turn gets a substitute of its own; every lookup follows them to the end
(`blueprint.substitutes` / `substituted`: `_materials`, `satisfied`, `dig_through`, `build_block_of`, the F10 view,
`apply_constructions`, `terrain._stamp`), and a new choice that would run round in a circle undoes the older one -
what was laid under the older choice still counts as built (`proj["subst_was"]`, `TownRegistry._accepted`: nobody
reaches through those walls, and no reload swaps them back for free).

### Who builds

`swarm_project` offers the work to adults (16-72, healthy) whose trade it is (builder, mason, carpenter, laborer) or
who sense a strong enough building signal nearby; the brain weighs it by how willing they are (`swarm.willing`, from
their tags). `why_joined` puts their reasons in words for the debug overlay. In the background (`background.py`)
the town's absent builders advance the project in order (`advance_project`), materials permitting.

### Finishing

`_complete` turns the lot into a building (anchors, rooms, door, beds, beauty), teaches the planner, moves homeless
people in and gives a new store an owner. The sign over a new shop's door - laid with its tile by the crew - keeps its
name and gets a line of the owner's own (`word_sign`, through the language model; "Since <year>" without one).

The scaffolding and the depot crate come down (`_clear_site`, kept with the town as `state["clearing"]` until it is
done), but never from under anybody. While someone is still up on the building (`_up_on`: on its roof, a wall top, in
its attic - three blocks or more above the ground floor) or up a column, it all stays: they climb down first, the
scaffolding being their way down (whoever's work has ended walks off down it; the path search steps from a roof onto a
column at any height of it, see navigation.md). Every five seconds `_clearing_step` looks again; after `GRACE` looks
(about a minute) anyone still up there is set down on the ground beside the building (`_set_down`, the last resort)
and the site comes down. People gone to the background while up there count too (their saved spot is looked at; nobody
climbs in the background, so they are set down at once: back in the world they stand beside the building, not in the
air). While the player is up there - on a column or on the building - it waits for them. Once a site is cleared to come
down (`rec["go"]`), sections and the crate in chunks nobody has loaded come down when the chunk is next loaded
(`apply_constructions` runs for every chunk that arrives, a new world's first session too); a site still waiting for
someone to climb down is never taken down by a chunk arriving (after a reload the people come back where they were and
climb down first). Before the last block round the attic (a space over a ceiling no stairs
reach, under more of the building: `_site_shape`) is laid, anyone still inside is set down outside (`_seal_check`):
nobody is ever shut in by the last roof course.

An improvement (lamp, bench, flowers) has no plot the chunk generator knows: a block of it laid while its chunk is not
loaded waits in `state["later"]` and goes in when the chunk is next loaded - never counted as laid and lost.

A chunk nobody saved is generated afresh with the town's overrides, so it shows a building as far as it has got. A chunk
saved on disk (someone changed something there: a player, people opening doors - not the weather, whose snow and ice
are laid again from `weather.json`, see weather.md) is read back as it was saved: `apply_constructions` replays into it
the progress of the projects still under way, and a building finished while such a chunk lay on disk is written into it
once when it next loads (`_replay_later` keeps the finished project's record and the saved chunks it covers in
`state["replay"]`; later changes to the building are not undone on later loads). A chunk is served to the browser the
moment it is read, before the game thread replays anything into it, so every block replayed is sent as an edit
(`_tell`) and path searches forget what they had cached there.

### Upgrading profession blocks

An owner whose town has the refined materials (iron, dark planks, nails for tier 2; steel, brass, gears for tier 3)
improves their profession block (`UpgradeStation`); the store restocks to a fuller shelf (`_station_tier`). It is
offered only when the stock covers what the upgrade really costs (`upgrade_cost`: what `upgrade_station` charges), and
an upgrade that fails all the same ends in "fail" - a cooldown, not the same wasted morning over again.

### Debugging

F10 (full NPC debug) draws, for every builder: cyan outlines of the next blocks they mean to lay (the first one
pulsing), a cross on their work spot, dashed green lines to the rest of the crew and to the depot, and a readout:
`BUILD <kind> done/total (%) <state>`, the next blocks, the crew, why they joined, what they wait for, the crew's
substitutes and the scaffolding up. The F7 diagnostics show the planner and street-style networks and the guild's last decisions.

## How to extend it

- **A new kind of project**: add it to `KIND_OPTIONS` (the planner's output grows: old `buildmind.json` files are
  then ignored and the planner starts fresh - say so in the commit), give it a prior in `PlannerNet.priors`, start it
  in `_maybe_start_project`, and a reward in `_complete`.
- **A new material rule**: extend `material_of` (what stock a block costs) and `substitute` (what may replace it).
- **A new blueprint generator**: set `meta["order"] = "storey"` and put stairs in `PH_WALL`; run
  `tests/test_npc_building.py` (every block supported, stairs before the storey above, slabs before walls).
- **A new builder behaviour**: keep it inside `Build`'s phases and answer questions through `ctx.build_*` hooks so
  the action stays testable.

## Known limits

- Roofs go up from scaffolding outside the walls (the eaves and the next courses) and from the courses already laid
  (the inner ones, walked up from the top of a column). In the test's worlds (a three-storey hip roof in seed 4242,
  flat roofs in 777 and 99) none or one block of a house needs a pole; the test allows 2%. What can still end with
  a pole, or any way at all once the front has waited too long: a steep roof's upper courses (two blocks up for
  every one in: nobody walks up them, and scaffolding outside reaches only the lowest four), a column whose foot
  nobody can get to (a walled garden, a neighbour's yard right against the lot) when no other column reaches, a
  block next to someone who will not step aside.
- Roof work is where small faults in climbing show: a climb down counted as a fall (builders came down hurt and then
  failed every move), a column on the depot crate (its foot cannot be entered), a step from a column top onto the
  roof with gravity on, a shove from someone standing close, a spot inside a roof going up (shut in when it closes),
  "any way at all" from across the town - together they once cost one block in ten of a three-storey house (most
  of its roof). Run `tests/test_npc_building.py` after any change to climbing, the Mover, separation or the spot
  search: it counts the poles and checks that no builder fell.
- A builder whose way to the site is awkward (a door into a pocket in a hillside) may never get there; they give the
  work up (their failures are not counted against the blocks) and the rest of the crew carries on.
- A crew forced to work round the clock collapses from exhaustion: builders rest like everyone else.
- `stuck_high` (the brain's "I'm stuck up here", GetDown) still looks only straight down to the first solid block, so it
  is never offered to someone on a roof. Builders do not need it (the scaffolding waits for them, and `_set_down` is the
  last resort); anyone else who got onto a roof by other means has no help from it - widening it would offer a leap from
  a balcony or an upper window to everyone whose path search came up short.
- Only house blueprints mark their re-tagged stairs (`mark_was`). A tower's stairwell (`mega.TowerBuilder`) moved into
  `PH_WALL` too but carries no mark: no project builds a megastructure, so no saved progress counts in its old order.

## Pitfalls

- Projects are saved with the town: never store a Blueprint or any object in a project dict (the caches in
  `towns.py` are keyed by the project's key and start time).
- `place_index` is the only way blocks of a project enter the world; it keeps `progress` (a prefix of the order) and
  `ahead` (blocks laid out of order) consistent and syncs the chunk-generator override. Never index a project's blocks
  with `bp.ordered()`: use `project_order(proj)`, which follows the order the project began in (`order_of`).
- Never look a substitute up one level deep (`subst[str(bid)]`): use `blueprint.substituted` (or `substitutes` for every
  block a cell may rightly hold), or a chain of substitutes is half applied.
- Site work in a chunk that is not loaded (`w.get` is None) is not done by skipping it: keep it with the town
  (`state["clearing"]`, `state["later"]`, `state["replay"]`) for `apply_constructions`.
- Blocks written straight into a chunk (`chunk.set`, as the replay does) reach no World listener: tell the browsers
  (`_tell`) and drop the chunk's navigation cache, or the browser draws (and collides with) what isn't there.
- Reach checks must use the same `dig_through` predicate everywhere (spot search, laying, the test), or builders
  stand where they cannot work.
- `npc.clinging` must be cleared when the action stops, or the person floats.
- Scaffolding is not solid on the server: up there a body is held only by `npc.clinging` (at work) or
  `nav.holding_on` (on the move). Anything that moves people - separation, a new path, a step aside - must leave
  someone holding on alone, or they drop the height of the column; and no spot, path or step-aside place of a builder
  may be one the rest of the building will close over (`closed_over`) - but only within its walls: under the eaves and
  on the doorstep nothing closes in, and a builder kept off the doorstep cannot get into the house.
