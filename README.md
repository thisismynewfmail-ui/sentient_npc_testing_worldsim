# Sentient World: Rust & Bloom

A first-person voxel world sim where every person is simulated: body, nervous system, genome,
mind, relationships, job, home and history. Towns are born, trade, build and grow on their own —
near you in full detail, far away in background processes — in a dark, mechanical world with
centuries of generated history.

The game is a local Python server (simulation, AI, world generation) with an HTML/WebGL client
(rendering, first-person play, UI). No third-party Python packages are needed.

## Play

**Windows:** run `buildhere/SentientWorldSim.exe`. The console window is the world server; the game
opens in your browser. Close the console (or use *Quit* in the menu) to save and exit. Saves live in
`buildhere/SentientWorldData/`. See `buildhere/README.txt`. To rebuild the exe on Windows, run
`buildhere/build.bat` (PyInstaller).

**From source (any OS):** Python 3.10+ and a WebGL2 browser.

```bash
python main.py
```

Options: `--port 8765`, `--no-browser`, `--data <folder>`, `--host 127.0.0.1`.

## Controls (all rebindable, two keys per action, in Settings)

| Action | Keys | Action | Keys |
|---|---|---|---|
| Move | W A S D / arrows | Inventory + 2×2 crafting | Tab / I |
| Jump / swim up | Space | Interact (talk, open, use) | E / right mouse |
| Sprint | Left Shift | Attack / break | left mouse |
| Crouch / sneak | C / Left Alt | Use item / place block | right mouse / F |
| Inspect NPC (inventory, mind, body) | F2 | Read thoughts | R |
| Admin top-down view | F6 | Debug overlay | F7 |
| Map | M | Party & reputation | P |
| Journal & news | J | Stock exchange | K |
| Draw / holster weapon | H | Chat / speak | T / Enter |
| Hotbar | 1–9, wheel | Drop item | Q |

Field of view defaults to 90°. *Bright Night*, *Skinnier bodies* (everyone one body form slimmer), seasons
(set / pause on a season), ageing (off = adults stop at 25), time speed, NPC thoughts, subtitles, your own
look (body, body form, skin, hair, eyes) and the LLM endpoint are in Settings.

## What is simulated

* **World** — erosion-shaped terrain, biomes, rivers, roads, caves and depths, ores; a history
  simulation from the year 1500 founds, grows, ruins and resettles hundreds of towns across several
  civilisations, recording events that people remember and talk about.
* **Towns** — a city engine plans districts (noble, market, residential, poor, farm, industrial…),
  streets and plots by culture, wealth and technology; a house engine builds every home and store
  room by room with navigable stairs and 3-block ceilings; megastructures (towers, halls, mines,
  docks, mills, lighthouses, cathedrals…). Stores exist where there is demand; a building with a
  door and a profession block *is* that kind of store. Towns collect resources, develop, start
  construction projects designed by NPC architects and scored by a beauty neural network, and grow
  faster when you donate. Buy a vacant house or commission one from the town's builders. Any building
  with a door and a profession block is that kind of store: put a butcher's block into a house, or into
  a room you built yourself (walls, roof, door), and it opens as a butchery with someone from town hired
  to run it; take the block out and it closes. Chests, profession blocks, beds and the like are used
  standing right beside them, by you and by NPCs.
* **People** — generated into the lore at world creation, saved one JSON file each
  (`saves/<world>/npcs/`), activated in full when you come near and simulated in background
  processes until they die. They are blocky, skin-textured figures in the style of Minecraft player
  skins (64×64 layout at double resolution): a head, a chest, waist and hips that bend, upper and
  lower arms and legs, and an outer layer over every part. Three body forms come from the genes and
  are inherited: classic (4 px arms), slim (3 px arms, the "thin" skin model) and skinny; adult women
  get a waist, curved hips and a small thigh gap, children keep child proportions. Faces are layered
  and animated: eyes with iris, pupil, highlight and lashes that blink and follow what the person looks
  at, brows and mouths that show 20 expressions, talking, blush and tears. Hair is built from layers
  and 3D pieces (long curtains, side locks, ponytails, twin tails, buns, braids...) that sway, and
  shows fully when a hat comes off. Diploid genomes with linkage and mutation give inherited faces,
  eye and hair colour, height, weight, body fat, body form, build and temperament; persona tags drive
  skills, values, clothing, hair, jobs, daily schedules and how someone stands (hands on hips, arms
  crossed, hands clasped, head tilted...). Bodies have blood volume, heart rate and pressure, oxygen,
  pain, fractures, infection, alcohol (Widmark), toxins and temperature, with touch sensors on body
  parts that feed emotions with their source and context. Minds have needs, 23 emotions with reasons,
  memories, thoughts, relationships, moral weighing of drives against self-control, and a small habit
  network that learns from outcomes; an optional LLM refines decisions and writes their words, notes
  and books. Sight cones, light and foliage-aware stealth, directional hearing, shame and modesty
  awareness, festivals and tavern dancing, courtship and family life (adults only, consensual, never
  explicit), pregnancy and birth with inheritance of looks, persona, belongings and home.
* **Clothing** — nine slots (face, inner/outer top, inner/outer bottom, socks, shoes, hat, jacket);
  the base layer is a smooth, featureless body in the person's skin tone with underwear and hosiery
  painted on it, the outer layer carries shirts, trousers, dresses and jackets, and skirts, hoods,
  hats, puffed sleeves and shoes are 3D pieces. Garments are items with quality 1–5 drawn as fading,
  dirt, frayed hems and rips (a rip shows what is underneath); they are chosen by gender, age, persona,
  culture, wealth, job and weather (children only ever get age-appropriate clothes); work and
  off-duty outfits; any trade or sale lowers quality one step.
* **Economy** — stores with real vendors restock from their own production at profession stations
  (which can be upgraded), dynamic prices from supply and demand, pawnshops full of what people sold
  them, a stock market of town companies traded by NPC strategies, dividends and a director that
  stages festivals, raids, plagues, booms, crashes, storms, caravans, scandals and plots (barons,
  villains, traitors, a bank CEO).
* **Nature** — wildlife, livestock and pets with genomes and breeding; flowers that cross-pollinate
  and blend colours; crops and saplings that grow; water that flows through floodgates; weather
  from air masses, fronts and cyclones with wind, humidity, rain, storms, snow and blizzards; snow
  settling on the world as it falls; creatures of the night and of the depths.

## Layout

```
main.py                 entry point (server + browser)
sentient/
  core/ world/          noise, chunks, terrain, world map, history, names, blocks
  build/                city engine, house engine, megastructures, aesthetics network
  life/                 genome, body & nervous system, persona, mind, NPC
  ai/                   navigation, perception, brain, actions, social, combat, swarm, LLM client
  sim/                  session loop, NPC manager & background simulation, towns, weather,
                        creatures, director, player interaction
  econ/ items/          market & stocks, items, clothing, crafting, inventory
  net/                  HTTP + WebSocket server
web/                    browser client: people (person.js, skin.js, face.js), world, UI (three.js r170 in web/lib)
tools/                  Windows cross-build (C launcher + payload builder)
buildhere/              SentientWorldSim.exe, build.bat, icon
tests/                  smoke test, building, store and collision tests, WebSocket client
```

## Tests

```bash
python tests/smoke_server.py
```

Creates a world in a temporary folder, joins over WebSocket, streams chunks, wakes NPCs, talks to one,
uses the admin panel, trades stock, saves, quits and reloads (about 10 seconds).

```bash
python tests/test_buildings.py
```

Generates a world, plans every town and builds every plot (about 4,500 buildings), then walks each one
with the NPC movement rules (`tests/walkcheck.py`): doors, beds, seats, counters, chests and profession
stations must be reachable, every store must have its stations, and plots must fill their lots without
overlapping each other or the streets. Wilderness crypts, shrines, watchtowers and camps are checked too
(about 30 seconds; pass a seed and map size to try another world).

```bash
python tests/test_stores.py
```

Profession blocks make stores: a house with a butcher's block becomes a butchery with a worker hired and
stock in the market, it can only be used standing beside it, taking the block out closes it, a room
built from scratch with a door becomes a store, a roofless pen does not, and the store survives a reload.

```bash
python tests/test_collision.py
```

Needs Node.js: compares the browser's collision boxes with the server's for every block, orientation
and fence neighbour combination (about 25,000 cases), so the player collides exactly like NPCs do.
