# World generation: the map, the chunks, the chronicle and the buildings

A new world is made in stages: the world map (land, rivers, biomes, sites), the history (peoples, towns, wars,
trade, a lost age), roads and the sites of the lost age, then the towns' buildings and the people. Chunks are
generated on demand from all of that, in worker processes, as a pure function of the seed, the world map, the
town records and the towns' dynamic overrides. Worlds remember the generation they were made with: generation 1
is frozen so old saves regenerate byte for byte; new worlds are generation 2.

## Files

| File | What it holds |
|------|---------------|
| `sentient/world/genesis.py` | `create_world(seed, size, progress)`: the stages and their progress fractions; `GEN_VERSION` |
| `sentient/world/worldmap2.py` | `WorldMap2`: height and moisture fields, draining (lakes fill, rivers find the sea), rivers with waterfalls, town sites, 28 biomes, `place_pois` (the sites of the lost age) |
| `sentient/world/terrain2.py` | the generation-2 chunk generator: ground, strata, caves and ores, water, flora, towns (stamped from blueprints with construction progress and substitutes), street features, the lost-age sites, spawn records (`FAUNA`) |
| `sentient/world/flora.py` | trees of every wood, bushes, ground cover, saplings |
| `sentient/world/history2.py` | `History2`: the lost age (precursors), the hidden Elder Remnant, peoples and towns year by year, rebuilding of ruins, contacts and stances, trade routes, `settle_pois` (names, builders, legends, relics, the tales towns tell), the chronicle told while it is written |
| `sentient/world/names.py` | cultures and their lexicons; names from founders (`founder_place`) and mother towns (`sister_place`) |
| `sentient/build/city_engine.py` | `TownPlanner`: districts, streets, plots, demand for stores, wells and public fountains (`_water`), lamps, the streetscape (sidewalks, zebra crossings, traffic lights, benches, planters, vending machines, torii); `plot_blueprint` |
| `sentient/build/house_engine.py`, `interiors.py`, `palettes.py` | homes, shops, cafés, noodle bars, arcades, konbini, museums, explorers' lodges: room programs, interiors, finishes and lights by culture and tier |
| `sentient/build/mega.py` | towers, halls, temples, pagodas and the other megastructures |
| `sentient/build/ancient.py`, `ruins.py` | the sites of the lost age (vault, temple, ziggurat, mountain gate, stone circle, dragon shrine); ruins that collapse believably (`collapse`) |
| `sentient/legacy/` | the frozen generation-1 generators (`city_engine_v1`, ...) |

## How it works

### Versions

`create_world(..., version=GEN_VERSION)` builds a generation-2 world; every town record carries `"gen": 2`, and
`plot_blueprint` sends specs without it (generation 1) to `sentient/legacy`. `tests/golden_v1.py` regenerates a
version-1 world and must print `ok   version-1 world generation is unchanged`: never change generation-1 output
(new optional parameters with defaults are fine).

### The world map (`WorldMap2.build`)

Fields of height and moisture on a grid (16 blocks a cell up to 4096 wide, 32 beyond), shaped into continents;
depressions are filled into lakes and every cell drains toward the sea, which gives rivers (with waterfalls where
they drop); town sites are chosen on good land near water; biomes come from height, moisture, temperature and the
rivers. The sites of the lost age are placed later on dry land (a mountain gate needs land in front of it).

### The history (`History2.run`)

1. **The lost age**: two to four precursor peoples, one after another, each ended by a fate (the Sundering, the
   Sleep, the Machine War...); their seats become the ruins and sites the explorers find.
2. **The hidden people**: the Elder Remnant founded on the remotest sites; their civilization and towns are
   `hidden` - off every map, list and chronicle until someone finds them (`Session.discover_town`); events that
   touch them are `secret`.
3. **The peoples**: founded in 1500 and simulated year by year to 2020 - growth, new towns (named after founders
   or mother towns), wars, plagues, dynasties, inventions; ruins are rebuilt after decades (often with their old
   names).
4. **Afterwards**: who knows whom and their stances (allied, friendly, neutral, wary, hostile, war), trade routes
   between friendly realms and from each capital, and the sites of the lost age get names, builders, legends and
   relics; each town hears tales of the sites and hidden valleys near it.

While it runs, `log()` reports notable events through the progress callback; `App.progress` collects them for
the New World screen, which tells them at a reading pace.

### Chunks (`terrain2`)

A chunk is ground and strata, caves and ores, water, flora, then any town that reaches into it (its plan from
`plan_town`, each plot's blueprint stamped - a building under construction only as far as its progress, with the
materials its builders substituted), the street features, the lost-age sites, and the spawn records for the
wildlife. Everything is deterministic from the seed and the inputs: workers can generate any chunk in any order.

### Buildings

Blueprints are local (the front door faces north, -z) and carry anchors (door, bed, seat, counter, station...)
that the simulation uses; `walkcheck` rules keep every anchor reachable with the NPC movement rules
(`tests/test_buildings.py`). Storeys are four high (slab plus three of air). Generation-2 blueprints are built by
NPCs storey by storey (`meta["order"] = "storey"`, see building.md).

## How to extend it

- **A biome**: add it to `worldmap.BIOMES` (append only), give it a rule in `WorldMap2`'s biome pass, ground and
  flora in `terrain2`, a look in `web/js/biomes.js`, and animals in `terrain2.FAUNA`.
- **A culture**: lexicon in `names.CULTURES`, palettes in `palettes.py`, clothing in `items/clothing.py`, values in
  `life/persona.py`; check `tests/test_world_v2.py` and `tests/test_structures_v2.py`.
- **A building kind**: a program in `house_engine.PROGRAMS` (or a builder in `mega.py`), a store in
  `city_engine.STORES` if it sells, demand rules; run `tests/test_buildings.py` and `tests/test_structures_v2.py`.
- **A lost-age site**: a builder in `ancient.py`, placement in `worldmap2.place_pois`, names and legends in
  `history2`, camera spots in `tools/poi_spots.py`.

## Pitfalls

- Block ids are append-only: saved chunks store ids.
- Chunk generation runs in worker processes: no session state, no randomness outside seeded generators.
- Never let a town plan depend on runtime state: dynamic changes go through `town_overrides` (progress, new
  buildings, substitutes, demolition).
- Hidden towns must stay hidden: filter with `Session.town_known` / `known_towns` in anything shown to the player
  (maps, lists, the chronicle, news).
