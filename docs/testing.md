# Testing

## The suite

Run from the repository root with Python 3.11+ (and Node.js for the collision test):

| Test | Time | Proves |
|---|---|---|
| `python tests/smoke_server.py` | ~10 s | a world can be created, joined over WebSocket, played (chunks, NPCs, talk, admin, market), saved, quit and reloaded |
| `python tests/test_npc_life.py [seed] [hours]` | ~2 min | people survive a game day (no deaths from thirst, hunger or cold), errands succeed, personal space holds, they learn their town, a witnessed theft is remembered and reported, a stranger can be talked into following and really follows, chat history persists, minds round-trip through saves |
| `python tests/test_npc_awareness.py [seed]` | ~35 s | feelings stay balanced and fit the persona (shame keeps joy down, temperament scales feelings, good things habituate, fear and loneliness don't), being watched by another NPC (not just the player) brings shame and hiding, beds broken or put in are noticed live (a sleeper wakes, a new bed is taken), Pause meters holds the needs without feelings or God mode, Save & quit returns promptly with the save on disk; people don't dither between two actions (quick back-and-forths over a town-hour), and someone underdressed with nothing to put on hides (or deals with the cold) without flip-flopping, flickering or stopping for the player |
| `python tests/test_creative.py [seed]` | ~20 s | creative mode holds the player's meters full, J catches a person in a capsule (gone from the world, not simulated, kept through a reload), J sets them down dazed, the canister holds six, survival lets the meters run again |
| `python tests/test_buildings.py [seed size options]` | ~30 s | every plot of every town is built and every door, bed, seat, counter, chest and station is reachable with the NPC movement rules (world options as JSON: `python tests/test_buildings.py 777 2048 '{"era": "future"}'`) |
| `python tests/test_world_options.py [slow]` | ~2-3 min (`slow` adds ~2 min) | the default options make exactly the world no options make (map, history, chunks) and save no options; broken values fall back; every terrain type generates with chunks and is what it says (one landmass, many islands, higher, dry and steep and banded with arches and hoodoos, cold with long coasts, flat with many broad rivers and wetlands, ice sheets and sea ice, green and hot, lava in craters); every era keeps its technology, peoples, inventions, kinds of town and stores, and the future builds in glass and neon; same seed and options, same world; every slider and site option changes what it should; the preview is quick; a world made through the App reloads with its options and regenerates the same chunks, the Load list shows its type, you can start in the wilderness or a capital; `slow`: a 16384 world is created in reasonable time with its far towns dormant, walking up to one wakes and peoples it, and it all survives a reload |
| `python tests/test_stores.py` | ~20 s | profession blocks make stores, can only be used standing beside them, rooms built from scratch become stores, stores survive a reload |
| `python tests/test_persistence.py [seed]` | ~15 s | everyone near is back at their exact spot after a reload (a sleeper still asleep in bed, someone moved with a capsule where they were put), far-off people keep their exact spot in the index, money, feelings, memories, clothes, pockets and needs survive, release and re-activation round-trip, and towns save their projects |
| `python tests/test_npc_states.py [seed]` | ~50 s | the dead fall, can't be talked to, grey and are gone after eight days (through a reload); God-mode NPCs never faint or drop below 1 point and heal a point a second; no seeing through walls or behind your back; pregnancy (never for a child) slows a woman and ends in a birth; no hunger/thirst holds only those meters; someone in their underwear in public feels it at once and onlookers react |
| `python tests/test_captivity.py [seed]` | ~50 s | door locks (player and path planner); someone locked in finds out, believes it, sharpens up, is heard, kicks the door in, escapes and means to report it; someone in a sealed box searches, calls (heard outside), loses hope, keeps their belief through a reload and gets out when a wall opens; strangers set down together dressed alike catch on and make off; routine checks are cheap |
| `python tests/test_collar.py [seed]` | ~15 s | the collar in slot 8, never on a child, on and off with the chain in hand, a yank, dragging (never past the chain, round corners), onlookers, a reload, reactions of their own, a dropped chain picked up again |
| `python tests/test_collision.py` | ~5 s | the browser and the server collide identically for every block, orientation and neighbour combination |
| `python tests/test_npc_building.py [seed]` | ~10 min | generation-2 blueprints go up storey by storey with every block touching something already there (stairs before the storey above, slabs before walls, roofs, then interiors); the planner chooses and learns, the style network tells streets apart, designs are scored; no reaching through walls, scaffolding outside the footprint; in a live world a crew claims separate stretches, raises a building block by block from within arm's reach with a clear line and never into anyone, takes the scaffolding and depot down, and F10 shows their plan; a missing material is waited for, then substituted (and the chunk generator builds with it); the background advances work; profession blocks are upgraded; the planner, styles and projects survive a reload |
| `python tests/test_culture_clothing.py [quick]` | ~80 s (`quick` ~10 s) | the Neon Prefectures and the Elder Remnant always get complete, decent outfits of their own people (both sexes, wealth 0-4, every age and season, work clothes for every trade, kits, uniforms, nightwear, newborns, shops), older saves dress them once in their own clothes, every new garment is paintable by skin.js, the older peoples' outfits are byte-for-byte unchanged, and in a live world their people stay in their own clothes through a night and a morning and after a reload |
| `python tests/test_wildlife.py [seed]` | ~30 s | the species catalogue agrees with the generator; a chunk's animals are taken once; a herd keeps together in its home range; deer run as one from the walking player (sooner than from a crouching one) and from a walking NPC; a hungry wolf pack stalks, chases, kills and eats a deer; day and night animals keep their hours; animals driven at a pit, lava and a deep moat never go over or in; thirsty ones drink at a bank; a bear hibernates, cranes leave and come back, snow hares turn white; a hunted-out region is found again and breeds back to its capacity; far groups fold away (thousands of them cost the tick nothing) and unfold where they were; taming, a following pet; a save and reload bring back every animal, group and region; an old save loads |
| `python tests/test_explorers.py [seed]` | ~40 s | routes from the map alone (round a lake, over a bridge, no cliffs); explorers by town size; supplies, preparing, departing; the background journey (trail, night camp); in the world near the player (walking the route, chunks asked for ahead, a real camp at dusk, sleeping in the fire's light, packing up, out of the world and back); an ancient site found without a telephone (known only on return) and a hidden town with one (known at once); work orders, road plans laid near the player, contact with a new people; guilds acting on their own (a few an hour when all are due); landmarks and ore noticed (and dug out); the clock turned back; a save and reload (orphaned expedition marks healed) |
| `python tests/test_weather_v2.py [seed]` | ~15 s | snow depth grows while it snows and melts while warm; snow is laid evenly by fixed per-column thresholds (exactly, in patches, a visible first layer, thin on leaves, never in hot lands, more in cold ones and up high) within the tick budget; never under a roof (and the browser's mesher marks faces under a roof out of the sky); it melts away and gives back the plants it buried; still water freezes and thaws; the whole weather state survives a save and reload exactly, and a world without weather.json loads; in the browser code (run in Node) biome tints differ, desert ground shows no snow beside a snowy biome, and steam, smoke, embers, fireflies and falling leaves all live in the air at once |

Run them all before a commit that touches the simulation. Several are stochastic (people make their own
choices); run a failing one again before chasing it, and make a check robust rather than lucky (wait for the
spot to clear, sample a peak over a run instead of one moment, set the time of day you need).

## Writing a test

Copy the pattern in `tests/test_npc_life.py`:

```python
app = App(ROOT, tempfile.mkdtemp())
app.settings["llm"]["enabled"] = False                 # templates only: deterministic and offline
app.new_world({"name": "T", "seed": 777, "size": 2048})
while not (app.job.get("done") or app.job.get("error")): time.sleep(0.2)
s = app.session; s.stop()                              # drive ticks yourself
conn = app.connect(FakeWS()); s._handle(conn, {"t": "join"})
# load the chunks around the player (w.request / w.wait_chunk), then:
for _ in range(ticks): s._tick(0.05)                   # 20 ticks = 1 s, 1000 ticks = 1 game hour
```

Then check outcomes with `check(condition, "what it proves")` and print a clear summary. Prefer checking
results (nobody died, the guard was told, the item moved) over internals. Wrap brain methods to count how
actions end when you need to find out why something fails (`Brain.step`, `Brain.switch`).

Useful long-run diagnostics to build into a scratch script when something goes wrong:

* **activity mix** - sample `brains[id].current.name` every few seconds; one activity eating half the day
  (fleeing, hiding, warming up, seeking solitude) points at a feedback loop;
* **action outcomes** - count done / fail per action and anchor kind; failures in the `go` phase are
  navigation problems, `start-fail` means the path search could not even start;
* **tick times** - the median should stay a few milliseconds and the 99th percentile well under 50 ms.

## Looking at it

The browser can be driven with Playwright (Chromium is preinstalled in the cloud environment): start the
server (`python main.py --no-browser --port 8830 --data <dir>`), open `http://127.0.0.1:8830/`, click
Continue, and use `window.__boot.game` to set the time (`link.send({t: 'admin', op: 'time', hour: 12})`),
move the admin camera, and take screenshots. `node tools/shots.mjs --data <dir> --shots shots.json` does all of
this for a list of shots (place, hour, weather, season, snow depth, wet ground, graphics settings; see the comment
at its top), keeping the camera alive in creative mode; `--options '{"terrain": "volcanic_isles", "era": "future"}'`
creates its world with world options. With software rendering on a busy machine, pass `--fps 8` (or 4):
headless Chromium otherwise queues frames it cannot finish and grows until it is killed; a smaller `--width`/`--height`
and a lower view distance in the data folder's `settings.json` help too (Chromium runs without its GPU watchdog, which
otherwise kills a slow software renderer: "Target crashed"). For people, render
`Portrait`s from `/js/portrait.js` with
appearances made by `sentient.life.npc.make_npc(...)` + `NPC(d).appearance()` and states such as
`{anim: 'despair', expr: ['crying', 1]}` - from the front and from the side (`spin`).

`node tools/outfit_shots.mjs` does this for clothes: it starts its own server, makes people with the server's
generator (`--culture neo,elder --n 8 --kind casual|work|winter|sleep --prof cook --season summer`) or dresses them
in chosen outfits (`--outfits set.json`), and saves one lineup per people - front, three-quarters, side and back -
plus their skin textures with `--skins`. It prints any browser console errors.
