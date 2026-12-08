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
| Full NPC debug (anywhere) | F10 | Screenshot | F9 |
| Creative mode | F4 | Capsule: catch / set down a person (creative) | J |
| Map | M | Party & reputation | P |
| Journal & news | J | Stock exchange | K |
| Draw / holster weapon | H | Chat / speak | T / Enter |
| Hotbar | 1–9, wheel | Drop item | Q |

**Creative mode (F4)** keeps your hunger, thirst, stamina, health and the rest full. In creative mode, look at
someone and press **J** to draw them into a capsule - it goes into the canister on the right of the screen (up
to six) - and press J again while looking at a spot to set the last one caught down there, like placing a block.
They come out dazed, with no idea how they got there.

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
  Feelings fit the person: temperament sets how strongly each one is felt, opposite feelings push each
  other down for as long as they last (shame keeps joy and affection low until the person changes
  something - gets dressed, gets away, is comforted), good things lose their shine when they keep
  coming, and nobody is mortified and delighted at once. Modesty answers to anyone's eyes - other people
  looking count just like the player - and someone seen underdressed hides or covers up. Furniture is
  noticed live: move or break a bed and its owner knows (a sleeper wakes up), put one in and they take it.
  Body-shape genes (bust, hips, waist, thighs, shoulders) give women hourglass, pear, athletic, slender
  and other figures (stylized and clothed); feelings show in the body as well as the face - slumped
  and head-down in sadness, trembling in fear, fists in anger, jumping for joy, crying into their hands,
  sinking to their knees and onto all fours in despair.
* **Memory and society** — every person keeps structured memories (who, what, where, how it felt, how
  important) indexed by small hashed vectors for relevant recall, strengthened by repetition and fading
  with time; a map of the places they know (wells, pantries, shops by what they sell, their work, fires,
  guards, danger) reinforced by every errand that works and weakened by those that fail; and intentions
  that new events raise or lower. A company meter (a social battery) makes loners and goths tire of
  crowds and leave, while long solitude makes people seek company, call out and eventually cry. Personal
  space keeps bodies apart. News, gossip and trades pass between people as real memories and real goods;
  witnesses walk to a guard (or telephone one) to report a crime, and guards patrol, pursue and confront -
  nothing is known unless someone saw it or was told. Talking with someone persists between visits and
  what they agree to do they actually do (follow you, wait, go home, give you something, dance, hug...),
  shown live in the conversation window.
* **Survival** — people drink at wells, taps, kegs, rivers and from their pantries, eat full meals, warm
  themselves by fires or under blankets, get out of the rain, bind their wounds, shoo vermin away, and
  sleep wherever is sheltered if they cannot reach a bed; the body defends its temperature (shivering,
  sweating) and harm from hunger and thirst builds over days.
* **Clothing** — nine slots (face, inner/outer top, inner/outer bottom, socks, shoes, hat, jacket);
  the base layer is a smooth, featureless body in the person's skin tone with underwear and hosiery
  painted on it, the outer layer carries shirts, trousers, dresses and jackets, and skirts, hoods,
  hats, puffed sleeves and shoes are 3D pieces. Garments are items with quality 1–5 drawn as fading,
  dirt, frayed hems and rips (a rip shows what is underneath); they are chosen by gender, age, persona,
  culture, wealth, job and weather (children only ever get age-appropriate clothes); work and
  off-duty outfits; any trade or sale lowers quality one step. Each trade has recognisable work wear
  (chef's whites, butcher's and smithing aprons, scrubs, cassocks, uniforms, hi-vis vests...), grown-ups
  have office and evening fashion, and everyone changes into pyjamas or a nightgown for bed.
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
  life/                 genome, body & nervous system, persona, mind, memory (episodes, places, intentions), NPC
  ai/                   navigation, perception, brain, actions, society (company, gossip, reports),
                        social, combat, swarm, LLM client
  persist/              background save writer
  sim/                  session loop, NPC manager & background simulation, towns, weather,
                        creatures, director, player interaction
  econ/ items/          market & stocks, items, clothing, crafting, inventory
  net/                  HTTP + WebSocket server
web/                    browser client: people (person.js, skin.js, face.js), world, UI (three.js r170 in web/lib)
tools/                  Windows cross-build (C launcher + payload builder)
buildhere/              SentientWorldSim.exe, build.bat, icon
tests/                  smoke test, NPC life, awareness and creative-mode, building, store and collision tests
docs/                   developer documentation: how every system works and how to extend it
```

## Developer documentation

`docs/` explains every system and how to extend it safely - start with [docs/README.md](docs/README.md).

## Tests

```bash
python tests/smoke_server.py
```

Creates a world in a temporary folder, joins over WebSocket, streams chunks, wakes NPCs, talks to one,
uses the admin panel, trades stock, saves, quits and reloads (about 10 seconds).

```bash
python tests/test_creative.py
```

About 20 seconds: creative mode holds your meters full, J catches a person in a capsule (out of the world, not
simulated, kept through a save and reload) and sets them down dazed where you look, the canister holds six,
and survival mode lets the meters run again.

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
python tests/test_npc_life.py
```

Runs a town for a game day without the LLM (about two minutes): nobody may die of thirst, hunger or cold,
eating and drinking errands must succeed, standing people keep their personal space, everyone learns where
water and food are, a theft seen by bystanders is remembered and reported, a stranger talked round really
follows, the chat history persists, and minds round-trip through saves.

```bash
python tests/test_npc_awareness.py
```

About 35 seconds: feelings stay balanced and fit the persona (shame keeps joy down, temperament scales
feelings, praise wears off but fear and loneliness don't), someone seen underdressed by another NPC - with
the player far away - feels it and hides, a sleeper wakes when their bed is broken and takes a new bed put
in its place, Pause meters holds hunger, thirst and tiredness without God mode or feelings, and Save & quit
returns at once with the save on disk.

```bash
python tests/test_collision.py
```

Needs Node.js: compares the browser's collision boxes with the server's for every block, orientation
and fence neighbour combination (about 25,000 cases), so the player collides exactly like NPCs do.
