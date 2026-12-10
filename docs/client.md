# The browser client

Files in `web/js/`. three.js r170 is loaded from `web/lib` through an import map (`three`).

| File | Job |
|---|---|
| `main.js`, `game.js` | boot, menu, the game loop (`Game._frame`), input actions |
| `world.js`, `mesher_worker.js`, `textures.js` | chunk meshes (in workers), the block atlas, the world shader |
| `env.js` | sky, sun, moon, stars, haze, rain and snow, and the light shared by world and people |
| `clouds.js`, `cloudfield.js`, `particles.js`, `emitters.js`, `glow.js`, `biomes.js` | blocky clouds and their shadows, ambient particles, lamp glow, biome colours (weather.md) |
| `entities.js` | NPCs, creatures and items from snapshots: interpolation, models, labels, speech bubbles |
| `person.js`, `skin.js`, `face.js` | people: the jointed blocky body, its painted skin and clothes, the animated face |
| `models.js`, `itemmesh.js` | creatures and held items |
| `panels.js`, `ui.js`, `settings.js`, `admin.js`, `debug.js` | windows, settings, admin view (F6), diagnostics (F7) and Full NPC Debug (F10) |

## Smooth movement (`entities.js`)

Snapshots arrive at 10 Hz carrying the server's `tick`. Positions are stamped with server time
(`tick * 0.05`), not arrival time. A render clock runs a little behind the newest server time; the margin is a
jitter buffer that grows with how unevenly packets arrive (0.12-0.4 s) and the clock speeds up or slows
down gently to hold it. Between snapshots positions are interpolated; past the newest one they continue along
the last step for at most 0.12 s, then hold. Gait speed comes from real ground speed, so a person never walks
on the spot. Teleports (more than 4 m in one step) snap.

## People (`person.js`, `skin.js`, `face.js`)

* `HumanModel(app)` builds the figure from the appearance sent by the server (`NPC.appearance()`):
  `_measure` turns sex, age, body form (`classic`/`slim`/`skinny`), fat, build and the body-shape genes (bust,
  hips, waist, thighs, shoulders, leg ratio) into box sizes in skin pixels; `build` makes the joints and boxes
  (a woman's torso steps in through the ribs and flares into the hips) and the 3D clothing pieces.
* `skin.js` `paintSkin` paints a Minecraft-style 64x64 layout (at 2 texels per pixel) - the underskin first,
  then underwear, trousers, tops, jackets, shoes, hair - plus extra areas for 3D pieces. Add a garment look in
  the painter for its `shape.kind`.
* `face.js` `FaceRig` draws the 16x16 face live: eyes with blinking and gaze, brows, mouth shapes, blush,
  tears; `EXPR` maps an expression name to eye, brow and mouth settings.
* `HumanModel.update(dt, state, ctx)` each frame: gait from speed, then the activity (`anim`: work motions,
  kneel, squat, dance, cheer, cry, despair, rage, phone...), then a pose (`_pose`: hands on hips, arms crossed,
  hug self, wave...), then the emotional body-language layer (`_emotionLayer`), foot planting and pelvis
  height, smoothing, skirts, look-at with head and eye limits, the face, hair and cape sway.

Extras on the model: `setRot(r)` greys a body as it rots (the `uRot` uniform mixes the skin toward grey; the
dead get no pose and hold nothing), `setPregnancy(f)` grows the belly (a box textured from the body's front
rows, base and over layers, on the spine joint; it shows from about f = 0.15 and grows to a full bump at
term), and `setCollar(on)` puts a steel band with a ring at the front round the neck (on the head joint;
`collarPoint(v)` gives the ring's world position for the chain). Poses for the chain: `dragged` (leaning
back, hands on the chain) and `collar_tug` (hands at the throat).

To add an animation: add a `case` in the activity switch in `update` (set joint angles on `p`; `swing(freq,
amp)` helps), and have the server set `npc.anim` to that name. For a pose: a `case` in `_pose` and `npc.pose`.
Check it with the portrait gallery (testing.md) from the front and the side.

## Creatures (`models.js`)

`CreatureModel(snap)` builds a rig of blocks by body plan (`BODY`: quadruped, small, bird, fish, insect, reptile;
legs on hip pivots, the head on a neck pivot at the front, -z) sized from the species' height and width, and the
species' own features from `LOOK` (ears, horns, antlers on males, beards, manes, humps, long hair, ringed or bushy
tails, crowns, wattles, glowing seams). `update` eases between poses by the server's `anim`: a walk cycle and head
bob with the ground speed, the head down for `graze`/`drink`/`eat` (a negative x-rotation of the neck: positive
lifts it), lying down for `sleep` (legs folded, birds' heads tucked), `alert` (head up; hares, marmots and red
pandas sit up), `stalk` (low), `attack` (a lunge), `warn` (big animals rear: `REARS`), `fly` (wings beat, legs
tucked) and `swim`. `entities.js` rebuilds a creature whose `coat` (a winter coat) or size (growing up) changed.
`node tools/creature_gallery.mjs` draws every species in every pose for checking.

## Light (`env.js`, `world.js`, `person.js`)

`env.js` computes, each frame, the sun (or moon) direction, a warm sun colour (golden at dusk, blue moonlight
at night) and a cool sky colour, and how much direct light falls (none under heavy cloud). It writes them to
the world shader uniforms (`uSunDir`, `uSunColor`, `uAmbColor`) and to `PERSON_LIGHT` (shared by every person
material). Blocks are lit by sky light (from the light engine) times sky + sun, plus warm torch light, smooth
ambient occlusion and fixed face shading indoors; people get wrap lighting, a faint rim and the warm tint of
nearby lamps (`setLight(brightness, torchShare)`). Both finish with the same soft highlight roll-off.

The direct light is golden and strong with the sun just above the horizon, and dimmed where cloud shadows pass.
Sky, clouds, haze, biome colours, snow cover and wet ground, ambient particles and lamp glow are described in
weather.md.

## Debug views

* F7 - diagnostics panel: render and server timing, weather, population, the learning networks.
* F10 - Full NPC Debug, anywhere: vision cones, hearing rings, what each NPC perceives, heard noises, paths,
  emotions and needs over every active person. `AWARE nn% seen by ...` is how watched that person feels -
  by anyone looking at them, other people as much as you (see npc-mind.md, "Being watched"); `SEES YOU` is
  their own awareness of you, and the vision fan glows red once they have spotted you. `METERS PAUSED`
  marks someone whose meters are paused. Works with or without the F7 panel.
* F6 - admin view: a free camera and the admin tools; click a person to inspect them (also F2). The NPC
  panel has God mode and **Pause meters** side by side.

## The collar chain (`chain.js`, `Game._chains`)

`Chain` is a Verlet rope of 34 rigid links between two pinned ends - the player's hand (in the viewmodel's place
in first person) and the collar's ring - or with the hand end free when nobody holds it (it trails along the
ground behind them). Each frame is split into substeps (stable at any frame rate): the free links move under
gravity with drag, the link lengths are relaxed 14 times in alternating sweeps (one-sided: a chain bunches up
and piles on the ground but never stretches), and every link is pushed out of the world's collision boxes
(`physics.blockBoxes`) with friction where it rests. `tension` reports how far beyond its length the ends are
pulled. It is drawn as one `InstancedMesh` of oval steel links, each a quarter turn from the last, and it
clinks when it snaps taut and rattles as it swings (`Audio.chain`). Its length is the server's leash length
less the hand's reach and the ring's offset, so it goes taut exactly when the person is being dragged.
`Game.leashPull(pos)` holds the player back past the chain's length (the harder they pull back - the
snapshot's `leash` value - the slower you go, and 1.3 m past it you stop); `{t: 'collar', id}` puts the collar
on or takes it off, `{t: 'collar_tug'}` yanks it (`Chain.tug` sends a wave down the links), and `{t: 'leash'}`
tells the client whose chain is in hand.

## Creative mode and capsules

F4 toggles creative mode (`{t: 'creative'}`): the server holds the player's needs, stamina and health full
(`Player.hold_full`), the HUD shows a CREATIVE badge and the capsule canister appears on the right
(`UI.updateCanister`: up to six glass capsules, each with a still portrait drawn once by the shared portrait
renderer; the chosen one is highlighted). Page Up / Page Down (`capsule_prev` / `capsule_next`, rebindable)
move the choice (`Game.capSel`); J (shared with the journal; in creative mode it is the capsule key) catches the
person under the crosshair (`{t: 'capsule', op: 'capture', id}`) or, if nobody is targeted, sets the chosen one
down at the block face you look at (`op: 'release'` with their `id`, like placing a block). `capsule_in` / `capsule_out` effects draw a glowing sphere streaking into you or bursting open.

## Placing and breaking blocks (`player.js`, `physics.js`)

* **Jumping** is integrated exactly under gravity (`moveEntity` moves by the mean of the velocities over each step), so
  a jump (8.1 up, `GRAV` 26) rises 1.26 blocks at any frame rate. The plain Euler step it replaced reached 1.02 blocks
  at 10 fps, 1.13 at 30 and 1.20 at 60 - too low to land on a block placed under you.
* **Placing**: a use press with a block in hand asks for the cell against the face looked at (`_requestPlace`). If your
  own box is still in that cell (the server's test: solid blocks other than carpet, layer, torch, sign, painting,
  banner, door) the request waits up to `PLACE_WAIT` (0.5 s) and goes out the moment you are clear of it
  (`_flushPlace`) - so looking down and jumping puts the block under your feet. Holding the button places again
  every `PLACE_REPEAT` (0.22 s), only for blocks (never re-opening a door or eating again). Each request is sent right
  after an `input` message with your position and carries `pos` itself: the server tests the block against your body
  where it is now (`Session._place_pos`, `body_in_cell`: the 0.3 half-width box, 1.8 tall, 1.5 crouched, 0.01 slack
  for rounding), not where you were up to 50 ms ago.
* **Prediction**: a broken block is drawn as air at once, and a plain cube you place is drawn at once
  (`_predictPlace`; blocks that turn to face you, carry contents or are logs wait for the server). The server answers
  every refused dig or place with what really is in that cell (`Session.resync_cells`, a `blocks` message to that
  client only), so a prediction never outlives the server's no.

## Things on the ground (`entities.js`)

Dropped items are entities in the `ents` snapshots: one missing from a snapshot leaves the map and the scene
(`Entities.forget`: out of the map and the group first, the model freed afterwards and guarded - a model that fails to
free can't keep it drawn, nor stop the next ones going), and a `pickup` message takes it away at once. Items are not
picked by the crosshair (`Entities.pick` skips them): they are walked over, never clicked, and must not stand between
you and the block you are aiming at. With no room in the pack an item stays where it is and the server says the pack
is full (at most every 30 s); part of a stack that fits is taken and the inventory is sent.

Messages the browser cannot parse are logged (`Link`, at most every 10 s) - the server never sends a bare NaN or
Infinity (`net/websocket.py dumps` writes them as null): a lost `ents` snapshot would leave every person, animal and
item on screen where it was.

## Labels and subtitles

Nothing is written under the crosshair for blocks or things on the ground; people and creatures still show
their name and what they are doing. What people say appears centre-screen with their name ("NPC World
Subtitles" in Settings > Gameplay > Display, `gameplay.subtitles`; every line goes through `UI.say`).

## People's looks

`npc_look` / `npc_app` messages carry a person's appearance; `Entities._setApp` rebuilds the model only when it
really differs from the one already shown (a rebuild restarts their animation).

## Nothing stays stuck on screen

`UI.closeAll` closes every window on its own (one failing can't stop the rest), hides the tooltip and cancels a
drag; `UI.tick` (every frame) hides a tooltip whose element has gone and drops a drag whose window closed; a
conversation window closes itself when its person dies, vanishes or walks off; and leaving a world shuts the
debug views down completely (`Debug.shutdown`: the F10 overlay, its labels and scan lines).

## Leaving a world

"Save & quit to menu" (`Game.quitToMenu`) shows "Saving the world...", waits for the server's reply (sent once
the save is on disk) but never more than 45 s, then tears the game down step by step (`Game.stop`: each step
guarded, so one failure can't leave the game half-closed and the menu never shown) and returns to the menu.
A second click while saving does nothing.
