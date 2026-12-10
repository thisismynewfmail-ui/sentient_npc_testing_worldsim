# Wildlife

The animals of the world: what each species is (a data catalogue), where it lives, how it lives (herds, packs and
flocks with home ranges, hunts, senses, rest, water, safe footing, seasons), how many of it a region can feed and
how numbers come back after hunting, how animals far from the player cost nothing, and how it is all saved. Kept
animals (pets, tamed livestock) and the things of the night use the same creature manager.

| File | Job |
|---|---|
| `sentient/world/fauna.py` | the species catalogue (pure data and functions; the chunk generators import it) |
| `sentient/world/terrain2.py` `FAUNA`, `_spawns` | generation 2: which species live in each biome, and one group per stocked chunk |
| `sentient/sim/ecology.py` | groups (`Herd`), regions (capacity, places, which chunks were stocked), breeding, return, seasons |
| `sentient/sim/wildlife.py` | behaviour (`WildMind`): senses, herd movement, flight, hunting, rest, drinking, safe ground, birds |
| `sentient/sim/creatures.py` | `Creature` and `CreatureManager`: the API the rest of the game uses, the tick, folding, saving |
| `web/js/models.js` `CreatureModel` | blocky models per species (`LOOK`) and their poses |
| `tools/creature_gallery.mjs` | a picture of every model in every pose (headless Chromium) |
| `tests/test_wildlife.py` | the behaviour, numbers and saving, checked in a flattened arena far from towns |
| `tests/test_town_safety.py` | towns are safe from the wild (and from raids, within bounds): a wasteland town among rad hounds and rats |

## The catalogue (`fauna.py`)

`SPECIES` gives every animal its body (`w`, `h`, `mass`, `speed`, `dmg`), the legacy temper the rest of the game
knows it by (`prey`, `neutral`, `predator`, `hostile`, `undead`, `pet`), the body plan the browser draws
(`model`), colour and drops - and how it lives: `diet`, `social` and `group` (sizes a group is born with),
`activity` (diurnal, nocturnal, crepuscular; `active_at(sp, hour)`), `habitat`, senses (`aware`, `hear`, `fov`),
`flee` (how close a person may come), `fight` (never, defend, territorial with `territory`, predator, hostile),
hunting (`prey`, `hunt_at`, `appetite`, `man_eater`, `night_hunter`), `tame` (pet, livestock, mount or None),
`move` (walk, swim, fly with `soar`/`hover`/`alt`, amphibious), `seasons` (hibernate / away), breeding (`rate`,
`litter`, `breed`), `range` (home range), `drop` and `climb` (safe footing), `endurance`, `thirst`, `coat`
(seasonal colours), `tint`, `spots`, `glow`, and `wild` (False for kept animals and night things). `get(sp)` fills
in the defaults; `legacy_table()` is the old tuple table `creatures.SPECIES` (NPC code, the client registry and
the admin spawn list read it). Species ids never change or go away.

## Groups and regions (`ecology.py`)

* **Taken once.** A chunk's spawn records come back every time an untouched chunk is generated again; the
  manager takes them only the first time (`Ecology.mark_seeded`, a bit per chunk in its region). Records of a
  chunk become one group (`Herd`, id `g<chunk>.<species>`), version-1 records (no `group` key) too.
* **Regions** are `REGION` (128) blocks square: `cap` (how many of each species it can feed: a group of n adds
  `max(n + 1, 1.4 n)`), `sites` (where groups lived), `gone` (when a species died out there), `t`.
* **Update** (`Ecology.update`, every 5 s; the regions around the player every time, the rest 160 at a time,
  each by the game time since it was last looked at): seasons (`away` species leave - live groups get mode
  `leave` and are folded once out of sight, folded ones are marked `away`; `hibernate` species sleep the season;
  both come back when it turns, migrants into their home range), logistic growth towards `cap` in the breeding
  seasons (a litter to a group with a grown female, `CreatureManager.birth`), and recovery: a region whose
  species dropped below a viable group for `RECOVER_DAYS` gets a few founders at one of its sites
  (`CreatureManager.new_herd`), which breed back up.

## Behaviour (`wildlife.py`)

`CreatureManager.step` calls `WildMind.herd_think(h)` for every live group twice a second and
`WildMind.update(c, dt, tier)` for every live animal each tick (every 4th tick with the summed time when it is
farther than `NEAR_R` from the player). A group's `mode` decides what its animals do:

* `forage`: the leader walks between goals in the home range (open, safe ground, grass for grazers, away from
  people) and grazes there; the others keep a slot near the leader (a sunflower spread), with separation and
  alignment, trotting to catch up.
* `flee`: something dangerous was sensed: all run from it, keeping together, while it is still sensed (the alarm
  lasts `ALARM_TIME` past the last sighting); stamina (`endurance`) runs out into a tired lope; birds take off.
* `hunt`: hunters whose hunger passes `hunt_at` (while awake, or when starving) pick a quarry within scent (young,
  hurt and near ones first; kept animals while their keeper is by never), stalk slowly and nearly silently, chase
  when seen or close, the pack's others spreading to its flanks, and bite (`CreatureManager.bite`: wounds against
  `fauna.kill_wounds`, which heal as the body does); out of breath, out of sight or after 150 s, they give up for a
  while (`hunt_cd`: no new hunt, of a person either, before it is up). People only for man-eaters past `man_eater`
  hunger or night hunters hungry in the dark (never in lamplight); hostile packs go for people on sight - but never
  for a person in a town (see Towns below). A bite needs a clear reach (`_reach_clear`): nothing bites through a wall,
  a closed door or a window.
* `retreat`: a hostile pack in a town (driven off, or after a quarry that got into one) lopes back out to its home
  range, away from the town, hunting nothing on the way.
* `eat`: around the kill; vultures (carnivores without prey) come down to any carcass in their range.
* `rest`: at the species' inactive hours and in storms: to a spot in cover (`_find_cover`: leaves overhead, trunks
  and bushes around) and asleep; sleepers see nothing and hear less.
* `drink`: thirst grows with game time; the leader finds the near bank (`_find_water`) and everyone drinks at the
  water's edge.
* `hibernate` / `leave`: see the seasons above.

Birds come down only on ground they can walk about (`_land`, `_landable`): over water or a treetop they fly on to one
of their group already down, the nearest open ground, or home (`_landing_spot`); one that finds itself on the water
or on leaves takes off again.

Per animal: `_sense` (sight: `aware` x light, the night-eyed keep most of it, inside `fov`, with a raycast line of
sight; hearing: footsteps by how much noise someone makes - the player's `noise`, an NPC's gait, a stalking hunter
almost none - and the loud noises in the NPC manager's noise list; crouching halves both how far a person is seen
and how close they may come) raises `alert`, then flight for the group, a watchful stand, a territorial warning
and charge (`_charge`), or a hunt. `on_attacked` (bites, and NPC/player attacks via `NPCManager.attack`) makes
fighters turn on the attacker and everyone else run.

**Safe ground.** Every step goes through `_go` → `_safe_dir`, which checks the grid cells the next body length of
the way crosses (`_cells`) and a little beyond with `_ground_ok`: no drop deeper than the species' `drop`, no lava,
fire or cactus, no water deeper than a block for walkers, no unloaded land, no wall it can't hop (fences never).
If the way is bad it turns aside, up to right round; with no way at all it stops. Movement uses
`nav.move_entity` (the same collision as people), in steps of at most a tick while a hop or a swim is under way (an
animal far from the player is moved every fourth tick: in one long step gravity ate its hop and it could not get up a
single block). Walkers that end up in water swim for the nearest bank they can climb (no more than a block above the
water; another one if they get no nearer) and scramble out onto it (`_to_shore`, `_nearest_land`, `_physics`).

Kept animals (`owner`): pets follow (and turn up beside their owner if left 40 blocks behind - `catch_up`, which
runs even while the pet's own land is not loaded: after a respawn far away, 'follow' pressed from afar, a reload),
`stay` holds them, tamed livestock graze about where they were tamed. Creatures outside the ecology (the walking dead,
things of the night, crawlers, raiders) run `_loose`: the old hunting rules (keep out of the light, give up on
unreachable quarry, slink off hurt) and are dropped beyond `DROP_R`; they don't go for people in a town either
(`_fair_game`) unless they rose from its graveyard, were struck a moment ago, or came to raid it.

## Towns are where people are safe

Wasteland towns sit among rad hounds and scavenger rats, packs that go for people on sight; they used to maul whole
towns to death (and the player in the street). Now (`CreatureManager.town_near`, `in_town`):

* **Homes and spawns.** A hostile pack (`fight` "hostile") never lives in a town or within `TOWN_MARGIN` (24) blocks of
  its edge (radius x 1.1) plus half its home range: `_clear_home` moves the home out, away from the town onto dry land
  of no other town, when the chunk's animals are taken, when a group wanders in (`new_herd`), and for packs an older
  save keeps in a town (when they unfold); with nowhere to go the group is not made. Its walks, dens and drinking
  places stay out of the town and its margin too (`_pick_goal`, `_find_cover`, `_find_water`). Wild animals that go
  for whoever comes near them (`fight` "territorial": bees, bears, crabs, scorpions, crocodiles, ember lizards) are
  kept out the same way with a narrower margin, `TERRITORY_MARGIN` (8) plus half their range (`keep_margin` gives
  each species its margin): a meadow town's wild bee colony is homed out past its edge - and an older save's colony in
  the street moves out when it first unfolds.
* **Charges.** A territorial animal never warns or charges a person standing in a town (or within `TOWN_EDGE` of
  it): only someone who strikes it is gone for, as anywhere.
* **Hunts.** No wild animal starts a hunt on a person in a town (or within `TOWN_EDGE` of its edge), and a hunt is
  broken off when the quarry gets into one - unless the pack was provoked there (struck by someone in the town: it
  goes after them for a little while). Packs in a town `retreat`.
* **Driven off.** Struck in a town, a hostile animal snaps back only while it is fit and only one person is going for
  it; hurt, or set on by two or more, the whole pack makes off. Townspeople raise the alarm, the weak get indoors and
  guards and the brave fight it (npc-mind.md).
* **Raids** (`start_raid`, from the director's announced raids and those explorers provoke) are the exception: their
  creatures come out of the wilds from one side, some way off, the town's bell rings, and they go for its people -
  until `RAID_TIME` is up, they are hurt, or the raid has cost the town `RAID_TOLL` of its people (at least one);
  then they withdraw (`raid_over`, `_withdraw`) and are gone. A raid never wipes a town out.

## Keeping the tick cheap (`creatures.py`)

* A spatial grid (`GRID` 32) answers `near(pos, r)` for animals and for every NPC's perception.
* Folding: live groups farther than `FOLD_R` (128) are folded into `Herd.dormant` records (id, sex or genome,
  position, birth, size) and unfold within `LIVE_R` (96) - after a long while about their den or home, else where
  they were (`_place`: on safe ground, and fish in the nearest water - a shoal's records are spread round one spot of
  water and some land on the bank). Animals nobody has met yet carry no genome: it follows from the world seed and their id. The pass
  runs twice a second and unfolds at most `UNFOLD_PER_PASS` groups, nearest first (new land arriving in a burst
  never stalls a tick), and at most `MAX_LIVE` wild animals are out at once. Only live groups think
  (`Ecology.live`), and only folded groups in the regions around the player are looked at (`Ecology.by_region`).
* Bodies tick once a second near the player (every 3 s farther); animals standing still skip physics.

## Saving

`creatures.json` (`CreatureManager.save`/`restore`): `eco` (regions with their stocked-chunk masks, capacities,
sites, gone times; every group, folded ones with their records) and `live` (every live wild or kept animal:
position, yaw, genome, group, needs, size and birth, injuries, owner, name, stay). Ids are kept (new ones are
numbered above every restored id). A world saved before this file existed loads with its pets beside the player
(from `player.pets`) and stocks its land as chunks load. The things of the night are not saved.

## How to extend it

Adding a species:
1. Add its entry to `fauna.SPECIES` (only what differs from `_BASE`), with drops that exist in `items.py`.
2. Add it to the biomes it lives in, in `terrain2.FAUNA` and in its `habitat` (the test checks they agree).
   Never touch `terrain.py` (generation 1 is frozen).
3. Give it a look in `web/js/models.js` `LOOK` (and `REARS` if it rears up); check it with
   `node tools/creature_gallery.mjs --species <id>`.
4. Run `python tests/test_wildlife.py`.

Adding a behaviour: give it a cause the animal senses or needs and a mode or state the client can show (`anim`);
keep every movement going through `_go` so the safe-ground check applies.

## Pitfalls

* A game hour is only 50 seconds of play: tests that run minutes must set the hour before each step
  (`test_wildlife.set_hour`, which also tells the regions a jump of the clock is not time lived through).
* `Creature.hostile` means dangerous to people right now (hostile and undead always, others while they hunt or
  charge a person): NPC fear, guards, "can't sleep with monsters nearby" and the red name tag read it. A wolf
  pack chasing a deer is not hostile.
* Animals kill each other without drops (the hunters eat it); only kills by people and other deaths drop items.
* `Ecology.groups` and its indexes (`by_region`, `live`) go together: add groups with `Ecology.add`, end them
  with `Ecology.lost` (which notes the region lost the species) or remove all three entries.
