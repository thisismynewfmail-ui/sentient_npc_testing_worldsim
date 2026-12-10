# Testing

## The suite

Run from the repository root with Python 3.10+ (and Node.js for the collision test):

| Test | Time | Proves |
|---|---|---|
| `python tests/smoke_server.py` | ~10 s | a world can be created, joined over WebSocket, played (chunks, NPCs, talk, admin, market), saved, quit and reloaded |
| `python tests/test_npc_life.py [seed] [hours]` | ~2 min | people survive a game day (no deaths from thirst, hunger or cold), errands succeed, personal space holds, they learn their town, a witnessed theft is remembered and reported, a stranger can be talked into following and really follows, chat history persists, minds round-trip through saves |
| `python tests/test_npc_awareness.py [seed]` | ~35 s | feelings stay balanced and fit the persona (shame keeps joy down, temperament scales feelings, good things habituate, fear and loneliness don't), being watched by another NPC (not just the player) brings shame and hiding, beds broken or put in are noticed live (a sleeper wakes, a new bed is taken), Pause meters holds the needs without feelings or God mode, Save & quit returns promptly with the save on disk; people don't dither between two actions (quick back-and-forths over a town-hour), and someone underdressed with nothing to put on hides (or deals with the cold) without flip-flopping, flickering or stopping for the player |
| `python tests/test_creative.py [seed]` | ~20 s | creative mode holds the player's meters full, J catches a person in a capsule (gone from the world, not simulated, kept through a reload), J sets them down dazed, the canister holds six, survival lets the meters run again |
| `python tests/test_buildings.py` | ~30 s | every plot of every town is built and every door, bed, seat, counter, chest and station is reachable with the NPC movement rules |
| `python tests/test_stores.py` | ~20 s | profession blocks make stores, can only be used standing beside them, rooms built from scratch become stores, stores survive a reload |
| `python tests/test_persistence.py [seed]` | ~15 s | everyone near is back at their exact spot after a reload (a sleeper still asleep in bed, someone moved with a capsule where they were put), far-off people keep their exact spot in the index, money, feelings, memories, clothes, pockets and needs survive, release and re-activation round-trip, and towns save their projects |
| `python tests/test_npc_states.py [seed]` | ~50 s | the dead fall, can't be talked to, grey and are gone after eight days (through a reload); God-mode NPCs never faint or drop below 1 point and heal a point a second; no seeing through walls or behind your back; pregnancy (never for a child) slows a woman and ends in a birth; no hunger/thirst holds only those meters; someone in their underwear in public feels it at once and onlookers react |
| `python tests/test_captivity.py [seed]` | ~50 s | door locks (player and path planner); someone locked in (an adult of ordinary nerve) finds out, believes it, is afraid, sharpens up, tries the door and shouts through it (heard outside), kicks the door in (with anyone who came to break them out), escapes and means to report it; someone in a sealed box searches, calls (heard outside), loses hope, keeps their belief through a reload and gets out when a wall opens; strangers set down together dressed alike catch on and make off; routine checks are cheap |
| `python tests/test_collar.py [seed]` | ~15 s | the collar in slot 8, never on a child, on and off with the chain in hand, a yank where the chain runs straight, dragging (never past the chain, round corners, through doorways, up steps), an onlooker who hadn't seen it yet, a reload, reactions of their own, a dropped chain picked up again (the player is hurt but can't be killed here: guards and family go for a kidnapper) |
| `python tests/test_compat.py` | ~10 s | the game stays valid Python 3.10+ (it runs from source on 3.10+, and the exe ships it as source for its bundled 3.12): every file parses with the 3.10 grammar, no f-string needs 3.12 (a quote of the enclosing kind, a backslash or a comment inside a replacement field), and every python3.10/3.11/3.12 found on PATH compiles every file and imports every module |
| `python tests/test_frozen_build.py` | ~30 s (skipped without PyInstaller) | `buildhere/build.bat`'s PyInstaller recipe still makes a working game: it builds the single-file program the same way (any OS), starts it, creates a world with the frozen program's worker processes, joins it, streams chunks, sees people, saves and closes cleanly with nothing in the console |
| `python tests/test_tools.py [seed]` | ~15 s | waypoint (starter kit, respawn, L back, broken = gone), creative palette, grave zombies only with the setting, the collar chain on a wall hook (tether, reload, take back, broken hook) |
| `python tests/test_collision.py` | ~5 s | the browser and the server collide identically for every block, orientation and neighbour combination |
| `python tests/test_npc_building.py [seed]` | ~4-6 min | generation-2 blueprints go up storey by storey with every block touching something already there (stairs before the storey above, slabs before walls, roofs, then interiors); the planner chooses and learns, the style network tells streets apart, designs are scored; no reaching through walls, scaffolding outside the footprint; in a live world a crew claims separate stretches, raises a building block by block from within arm's reach with a clear line and never into anyone (the roof too: at most 2% with a pole), nobody falling off the scaffolding or the roof, takes the scaffolding and depot down, and F10 shows their plan; a missing material is waited for, then substituted (and the chunk generator builds with it); the background advances work; profession blocks are upgraded; the planner, styles and projects survive a reload |
| `python tests/test_culture_clothing.py [quick]` | ~80 s (`quick` ~10 s) | the Neon Prefectures and the Elder Remnant always get complete, decent outfits of their own people (both sexes, wealth 0-4, every age and season, work clothes for every trade, kits, uniforms, nightwear, newborns, shops), older saves dress them once in their own clothes, every new garment is paintable by skin.js, the older peoples' outfits are byte-for-byte unchanged, and in a live world their people stay in their own clothes through a night and a morning and after a reload |
| `python tests/test_wildlife.py [seed]` | ~30 s | the species catalogue agrees with the generator; a chunk's animals are taken once; a herd keeps together in its home range; deer run as one from the walking player (sooner than from a crouching one) and from a walking NPC; a hungry wolf pack stalks, chases, kills and eats a deer; day and night animals keep their hours; animals driven at a pit, lava and a deep moat never go over or in; thirsty ones drink at a bank; a bear hibernates, cranes leave and come back, snow hares turn white; a hunted-out region is found again and breeds back to its capacity; far groups fold away (thousands of them cost the tick nothing) and unfold where they were; taming, a following pet; a save and reload bring back every animal, group and region; an old save loads |
| `python tests/test_explorers.py [seed]` | ~40 s | routes from the map alone (round a lake, over a bridge, no cliffs); explorers by town size; supplies, preparing, departing; the background journey (trail, night camp); in the world near the player (walking the route, chunks asked for ahead, a real camp at dusk, sleeping in the fire's light, packing up, out of the world and back); an ancient site found without a telephone (known only on return) and a hidden town with one (known at once); work orders, road plans laid near the player, contact with a new people; guilds acting on their own (a few an hour when all are due); landmarks and ore noticed (and dug out); the clock turned back; a save and reload (orphaned expedition marks healed) |
| `python tests/test_fast_travel.py [seed]` | ~90 s | visiting (the start town at once, walking into a town, hidden towns only once found, kept through a reload, an older save starts with the start town and where you stand); refusals (not visited, already there, seated, mid-air, swimming, a dangerous animal, someone coming after you, bleeding, shut in, a journey you would not survive, already on the road, browser positions ignored on the road); arrival in a town's centre (standable, not in a block, water or a building, chunks loaded, `correct` and `hud` at once) and beside your bed; the party comes along, one told to wait stays and lives through the hours, the person on the chain and the dog come too; the clock moves on by exactly the journey (past midnight and into the next season) and everything sees it: the people left behind caught up by the background (a long gap in pieces, nothing lost), towns developing and building, the stock market, dividends and shops, the weather and the ground, the wild folded away and every region moved on, an expedition far away walking on, a crop and a sapling growing, items on the ground ageing and going, the player and a companion hungry, thirsty and tired and eating from the pack; a save on the road finishes the journey; the explorers' endpoint lists parties in the world and far away, and they move |
| `python tests/test_map_creative.py [seed]` | ~1 min | creative fast travel anywhere: an unvisited town, a hidden town, a site of the lost age, a party of explorers far away and the map marker are destinations in creative mode and refused in survival (with the physical refusals kept in creative: already there, already on the road, seated, open water); every arrival on standable open ground (not in a block, water, lava, a building's footprint, a tree's crown or the air, nothing built overhead, chunks loaded, `correct` and `hud` sent), the people there awake (each once, nobody in a wall) and the wild animals about unfolded; an expedition brought into the world exactly once at its place (in step with the explorers' endpoint), its members on the ground, its camp placed when camping (nobody standing in the fire), walking on afterwards; the clock moves on by the journey, "arrive at once" passes no time; the map's view and marker saved, restored, cleared, validated, and an older save loads with neither; flight accepted only in creative, no fall damage in creative |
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
at its top), keeping the camera alive in creative mode. With software rendering on a busy machine, pass `--fps 8`:
headless Chromium otherwise queues frames it cannot finish and grows until it is killed. For people, render
`Portrait`s from `/js/portrait.js` with
appearances made by `sentient.life.npc.make_npc(...)` + `NPC(d).appearance()` and states such as
`{anim: 'despair', expr: ['crying', 1]}` - from the front and from the side (`spin`).

`node tools/travel_shots.mjs --data <dir> --out <dir>` photographs fast travel: it visits two towns, sends explorers
out (far away and near you) and lets them spread, opens the map on a visited town's travel panel with an expedition's
tooltip under the mouse (`map_travel.png`), travels there and saves the screen on the road (`travel_road.png`), on
arrival (`travel_arrive.png`) and the place you arrive (`arrived.png`); it prints any browser console errors.

`node tools/map_creative_check.mjs --data <dir> --out <dir> [--fps 8]` checks the map and creative mode in the browser and
photographs them: Escape with the map open closes it without the pause menu (also with the browser's habit of letting a
pointer lock go as Escape comes up imitated), the same for the inventory, the journal and the pause menu itself; the zoom
and centre kept after closing and opening and after a reload; a right-click sets the marker and a second one removes it
(and the server keeps it); the beacon drawn on the ground near (`beacon_near.png`) and far (`beacon_far.png`) with a sane
on-screen size, the compass diamond, the map with the marker (`map_marker.png`) and creative mode's map (`map_creative.png`);
a double-press of Space flies in creative mode and lands again, and does nothing in survival; no console errors.

`node tools/outfit_shots.mjs` does this for clothes: it starts its own server, makes people with the server's
generator (`--culture neo,elder --n 8 --kind casual|work|winter|sleep --prof cook --season summer`) or dresses them
in chosen outfits (`--outfits set.json`), and saves one lineup per people - front, three-quarters, side and back -
plus their skin textures with `--skins`. It prints any browser console errors.
