# World generation: the map, the chunks, the chronicle and the buildings

A new world is made in stages: the world map (land, rivers, biomes, sites), the history (peoples, towns, wars,
trade, a lost age), roads and the sites of the lost age, then the towns' buildings and the people. Chunks are
generated on demand from all of that, in worker processes, as a pure function of the seed, the world map, the
town records and the towns' dynamic overrides. Worlds remember the generation they were made with: generation 1
is frozen so old saves regenerate byte for byte; new worlds are generation 2.

## Files

| File | What it holds |
|------|---------------|
| `sentient/world/genesis.py` | `create_world(seed, size, progress, options=None)`: the stages and their progress fractions; `GEN_VERSION` |
| `sentient/world/options.py` | the world options of the New World screen: `TERRAINS`, `ERAS`, settlement and lost-age kinds, `SIZES` (with measured costs), `normalize`, `map_opts` / `hist_opts` (the non-default parts the map and the history keep), `schema()` (served at `/api/world_options`) |
| `sentient/world/landforms.py` | terrain types and shaping sliders: `profile(opts, size)`, `fields`, `base_height`, `post_column` (lava, ice sheets, sea ice and the biomes that follow), volcanoes (`cone`), canyons, fjords, `climate` |
| `sentient/world/preview.py` | `preview_png(seed, size, opts)`: a quick low-resolution sketch of the land for the New World screen (`/api/preview.png`) |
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

Fields of height and moisture on a grid (16 blocks a cell up to 4096 wide, 32 up to 16384, 64 for 32768), shaped into continents;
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

## World options (the New World screen)

`sentient/world/options.py` describes every option; `web/js/menu.js` builds the screen from `options.schema()` (sections,
a short description under each option, an Advanced fold) and asks for a sketch of the land as you change them
(`world/preview.py`: heights and biomes sampled on a 128 x 128 grid straight from the fields, the largest rivers from a
quick drainage of it - about a second for any size). `App.new_world` normalizes what was sent (unknown or broken values
fall back to the defaults) and `create_session` hands it to `create_world(..., options=)`.

**Defaults are exactly the old worlds.** Every option's default reproduces the world made before options existed. The
map keeps only the options that differ (`WorldMap2.opts`, saved as `opts` in `map.json`), and so does the history (`opts`
in `history.json`); a world without `opts` - every world made before options, and every world made with the defaults - is
generated exactly as before: `WorldMap2.P` (the landform profile) is `None` and none of the new code runs. Worker processes
get the options with the map features, so chunks of a world with options regenerate identically. `world.json` keeps the
full set (`world_options`) and a short type for the Load list (`world_type`, e.g. "Canyonlands, Ancient").

### Terrain types and sliders (`landforms.py`)

A world with land options (or larger than 8192 blocks: their continents grow with the map) is shaped by a profile of numbers
(`profile`): the land shape (continents, one round supercontinent, scattered islands, volcanic islands), how high mountains
and hills rise, uplift, terraces, canyons, valleys, fjords, glaciers, sea ice, volcanoes, wetlands, how many and how broad
the rivers, how many basins keep their lakes, how far the climate shifts. `fields` replaces `WorldMap2._fields_raw` (the
eight slow fields: land, mountains, temperature, humidity, blight, hilliness, mesas, uplift) and `base_height` the natural
height; `post_column` adds to `WorldMap2.column` what such a column may carry - `lava` (the lava level in a crater), `ice`
(the thickness of an ice sheet or glacier), `sea_ice` - and moves biomes where the land calls for it (the upper slopes of a
cone are volcanic, glaciers snowy, wet river plains swamps, the canyon tablelands badlands).

| Terrain | What makes it |
|---|---|
| Continents | WorldMap2's own continents (only the sliders change them) |
| Pangaea | one landmass filling the middle of the map whatever the seed (the continent noise only breaks its coast and interior), a dry deep interior, an old mountain spine |
| Archipelago | island noise at a third of the continents' scale, island groups, shallow seas, sea stacks |
| Highlands | broad uplift raised in 9-block steps with escarpments, deep valleys cut along ridged lines, more and higher mountains, ice on the heights |
| Canyonlands | a high tableland and an open desert floor meeting at stepped cliffs (buttes and mesas are islands of tableland), winding canyons cut down to the floor in 4-block benches; hot and dry; banded walls, arches and hoodoos in the chunks |
| Fjords | sounds cut below the sea along ridged lines into the coastal band, mountains straight out of the sea, skerries, cold, glaciers up high |
| Great Rivers | low and flat, many rivers (a lower flow threshold), broad ones widening into estuaries, more lakes, swamps along the rivers |
| Frozen World | much colder: ice sheets over the cold half (packed ice with drifts of snow), glaciers, sea ice; nobody builds on the ice |
| Tropical World | much warmer and wetter: jungle, bamboo, savanna, swamps and palm beaches |
| Volcanic Isles | islands, and cones on a jittered 640-block grid with lobed flanks and gullies, craters with lava lakes (the awake ones), black rock above and green below; nobody builds on a cone |

Sliders (-1 .. 1, 0 = as the terrain type has it): sea (a land bias and where the open sea begins), mountains (how many and
how high), ruggedness (hills, detail, cliffs, terraces), rivers (flow threshold, width, lakes), climate (temperature), biome
size (the scale of the climate and variety noises).

In the chunks (`terrain2`, only for worlds with a profile, `ctx.P`): `ice` columns become packed ice with snow drifts,
`lava` columns a lava lake on obsidian and basalt, `sea_ice` water pack ice with floes; dry columns of the canyon country are
banded (terracotta layers on every wall); rock formations come from `_region_forms` (128-block regions, never near towns,
roads, water or ancient sites): natural arches (a band of banded rock on two legs, open beneath), clusters of hoodoos
(slender banded columns with sandstone caps), sea stacks in the shallows. Everything is plain blocks: NPC navigation needs
nothing new, and towns are only placed on level ground (never on ice sheets or the flanks of a volcano).

### Eras (`history2.py`, `city_engine.py`, `palettes.py`)

The calendar is the same in every era: the chronicle runs from 1500 to the present, 2020, and the clock goes on from there.
Each world counts the years of its own reckoning; the era decides what those centuries hold. Shifting the timeline instead
would touch every system that reads a year (ages and births, backstories, the clock, saved dates) for nothing a player would
notice; varying the technology changes everything they do notice.

* **Peoples** (`ERA_CULTURES`): the ancient world has the Sun, Aurelian, Verdant, Stone, Hearth and Frost peoples (no Iron
  magnates, no Meridian, no Prefectures); the industrial age the Iron and Meridian peoples among the older ones; the modern
  and future worlds the Meridian and the Prefectures first. Every people starts near the middle of the technology range
  (growth and expansion as in a mixed world) and settles where it must. A world of one terrain type lets the peoples at home
  in it rise first.
* **Inventions** (`ERA_INVENTIONS`): bronze casting, the arch and the aqueduct in the ancient chronicle; the printing press,
  the galleon and the bank in the age of sail; fusion and thinking machines in the future.
* **Technology** (`ERA_TECH`, `_era_tech`): every town's and people's technology is mapped into the era's range (ancient
  0.04-0.27 ... future 0.93-1.0); the hidden people keep a lead. The city and building engines already key on it: street
  materials, lamps, glass, toilets, which stores exist (`STORES` tech windows), towers and factories.
* **Kinds of town** (`_finalize_opts`): no metropolis or factory town before the industrial age, factory towns in it,
  metropolises for the capitals of the modern and future worlds; fewer camps and more hamlets before the machine age.
  Warlike ages are kept from leaving half the world in ruins (past the share the world asked for, people came back to the
  places razed in the wars).
* **Towns carry `era`** (and so do the building specs): `city_engine.ERA_NO_STORES` (no café, bank or arcade in the ancient
  world, no scriptorium or stables in the future), `ERA_STORES` (the stores every town of the age has, early in its list:
  temples, masons and potters in the ancient world, scriptoria, armouries and bowyers in the medieval, printers, banks,
  jewellers and glassworks in the age of sail, machine shops in the industrial age, cafés, konbini, arcades and museums in the
  modern and future worlds), `TownPlanner._era_megas` (the great temple of an ancient city, lighthouses in the age
  of sail, factories and warehouses in the industrial age, towers in the modern and future ones), `palettes._future` (white
  composite, tinted glass on steel, LED light, flat roofs, neon trim), and hide tents instead of scrap in camps before the
  machine age (`mega.OpenBuilder._camp`). Clothing follows the peoples.

Mixed is the world as before eras: towns without `era` are planned and built exactly as they always were.

### Settlements and sites

* **Density** (-1 .. 1): the number of town sites (`WorldMap2.town_target`) and their spacing.
* **Kinds of settlement**: a kind left out becomes the nearest kind allowed (`history2.KIND_FALLBACK`).
* **Sites of the lost age** (0 none .. 2 many) and their kinds: `place_pois` regions shrink or grow, only the kinds chosen.
* **Ruins** (0 few .. 2 many): the share of unclaimed sites that are the lost age's ruins, towns razed in the wars raised
  again or small places abandoned, and the wild ruins, crypts and towers (`terrain2._wild_structures`).
* **The hidden people** on or off (`History2._found_hidden`).
* **Where you start** (a player option): a town, a city, a village, hamlet, farm, fishing or mining town, fortress,
  monastery, a capital, anywhere, or the wilderness (`Session._wild_spawn`: dry, level ground 120-260 blocks from a town, by
  a road if one passes).

### Sizes

`options.SIZES` lists the sizes offered and what creating one costs (shown on the New World screen). Measured on the 4-core
development machine (seed 1234, default options) while other work kept it busy (a load of 6-7; at a load of 20 the same
took about twice as long):

| Size | Towns | Creation | Peak memory | Save after creation | People at creation |
|---|---|---|---|---|---|
| 2048 Region | 57 | 7 s | 77 MB | 12.5 MB | 991 |
| 4096 Continent | 150 | 16 s | 161 MB | 37.5 MB | 3,123 |
| 8192 Vast lands | 369 | 31 s | 296 MB | 82.5 MB | 6,930 |
| 16384 Huge | 802 | 22 s | 249 MB | 22 MB | 1,308 (the rest as their towns wake) |
| 32768 Immense | 1,743 | 28 s | 302 MB | 24 MB | 1,188 (the rest as their towns wake) |

In play, a 16384 world ticks like a 4096 one (median 10 ms, 99th percentile 77 ms over 800 ticks with people around; the
spikes are path searches, as in every world); a dormant town 900 blocks away wakes about a second after the player comes in
range and is peopled within the next second.

What makes the largest worlds possible:

* the grid: 32-block cells up to 16384, 64-block cells for 32768 (a 512 x 512 grid either way; distances once counted in
  cells - near a river, the coast, a lake - are scaled); the slow fields of every cell are computed by worker processes
  (`WorldMap2._rows_parallel`: the same numbers one process would compute);
* town counts grow more slowly than the area beyond 8192 (`town_target`), and the lost age's regions are larger;
* spatial buckets wherever every town or site was compared with every other (`place_pois`, `settle_pois` - exactly the same
  choices), fewer samples for a town site's level, the map's grid to rule out the sea before a slow column look-up, the
  weather's climate read from the map grid and a weather grid that stays 64 x 64 (`Weather.__init__`), and the town at a
  point found in 256-block buckets (`TownRegistry.town_at`);
* **dormant towns** (`TownRegistry.dormant`, from `options.LAZY_SIZE` = 16384): at creation only the towns within
  `HOME_RADIUS` (1500 blocks) of where you start, and the capitals, are surveyed and peopled. The others are planned and on
  the map (their chunks generate as usual) but have no building directory and nobody living there yet. A dormant town wakes
  when the player comes within `WAKE_RADIUS` (1100 blocks; at most three surveys queued, but one the player is standing in
  always goes in), and every `WAKE_TRICKLE` seconds the nearest one wakes anyway, so the world fills in. The survey always
  runs in a worker process (`TownRegistry.wake`; a metropolis takes about half a second, never on the game thread); a survey
  that fails is asked again, and after three failures the town is left as an empty place. A woken town is peopled a
  household at a time (`NPCManager._populate_iter` / `_populate_step`, at most ~6 ms a tick);
  its people then live in the background like everyone else, its explorers form a guild, and it saves like any other town.
  Dormant towns sleep: no development, no projects (in `TownRegistry.step` and in the hours a fast-travel journey works
  through, `Travel._world`), and their files are written once (`towns/_dormant.json` lists them). The map shows a dormant
  town with "about N people" (`map_info` sends `asleep`: the people it will have) instead of a population of nobody.

## How to extend it

- **A terrain type**: add it to `options.TERRAINS` (key, label, description), give it a profile in `landforms.profile`
  (reuse the existing knobs where you can; a new shape needs a branch in `landforms.fields`, a new feature goes in
  `landforms.base_height` / `post_column` and, for blocks, `terrain2`), add a check to `tests/test_world_options.py`, and
  look at it (`node tools/shots.mjs --options '{"terrain": "..."}'`).
- **An era**: `options.ERAS`, then `history2.ERA_CULTURES`, `ERA_TECH`, `ERA_INVENTIONS`, `city_engine.ERA_NO_STORES` and
  `TownPlanner._era_megas`; a palette tweak in `palettes.palette` if the age needs its own look; run
  `tests/test_world_options.py` and `tests/test_buildings.py <seed> 2048 '{"era": "..."}'`.
- **An option**: `options.DEFAULTS` (with a default that changes nothing), `MAP_KEYS` / `HIST_KEYS` (who keeps it),
  `normalize` and `schema`; read it where it acts with `opts.get(key, default)` so worlds without it are made as before.

- **A biome**: add it to `worldmap.BIOMES` (append only), give it a rule in `WorldMap2`'s biome pass, ground and
  flora in `terrain2`, a look in `web/js/biomes.js`, and animals in `terrain2.FAUNA`.
- **A culture**: lexicon in `names.CULTURES`, palettes in `palettes.py`, clothing in `items/clothing.py`, values in
  `life/persona.py`; check `tests/test_world_v2.py` and `tests/test_structures_v2.py`.
- **A building kind**: a program in `house_engine.PROGRAMS` (or a builder in `mega.py`), a store in
  `city_engine.STORES` if it sells, demand rules; run `tests/test_buildings.py` and `tests/test_structures_v2.py`.
- **A lost-age site**: a builder in `ancient.py`, placement in `worldmap2.place_pois`, names and legends in
  `history2`, camera spots in `tools/poi_spots.py`.

## Pitfalls

- A world without options must not take a single new branch: guard new code with `if self.P is not None`,
  `if self.opts.get(...)` or `if self.era`, never by multiplying by a default of 1.0 or adding 0 (floating point and random
  streams must stay exactly as they were). `tests/test_world_options.py` compares a default world with one made without
  options - map, history and chunks.
- Options must reach the chunk workers: anything the chunks depend on belongs in `map_opts` (saved with the map features).

- Block ids are append-only: saved chunks store ids.
- Chunk generation runs in worker processes: no session state, no randomness outside seeded generators.
- Never let a town plan depend on runtime state: dynamic changes go through `town_overrides` (progress, new
  buildings, substitutes, demolition).
- Hidden towns must stay hidden: filter with `Session.town_known` / `known_towns` in anything shown to the player
  (maps, lists, the chronicle, news).
