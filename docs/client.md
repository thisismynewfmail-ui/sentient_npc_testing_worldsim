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
| `map.js`, `travel.js` | the world map (visited towns, the travel panel, explorers away from home, live) and the screen while on the road |
| `signs.js`, `signtext.js`, `signedit.js` | the lettering on signs (an atlas layer per sign, drawn in its people's style), its layout, the sign editor |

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

## The world map and fast travel (`map.js`, `travel.js`)

`MapWindow` (M) draws the server's map image, rivers, roads and towns on a base canvas (redrawn when you pan, zoom or
something changes) and a live layer on a second canvas over it (`drawFx`, every frame while the map is open). On
opening it asks `GET /api/travel` for the towns you have visited (`visited`, `here`): those get a gold ring and a bold
name, the one you are in "you are here". Clicking a town (a click is a press and release that did not drag) selects it
and opens the travel panel at the right: for a visited town it asks `GET /api/travel/plan?to=<id>` and shows the
distance by road (and by boat), the journey's length on foot or riding with its nights and rests, when you set off and
arrive (clock labels), where you arrive (beside your bed, in the square...), who comes along and who stays, what your
pack holds and how you will be on arrival, and a Travel button - or, if the server refuses, the reason in red with the
button disabled. The planned route is drawn dashed on the map. Travel sends `{t: 'travel', to}`; a refusal comes back
as `{t: 'travel', phase: 'refused', reason}` (shown in the panel) and a notification.

Explorers away from home: the map polls `GET /api/explorers/away` every 1.5 s (`POLL_MS`) while it is open and draws
each party between its last two positions (interpolated over the poll interval, so the icons glide): a compass diamond
for an expedition, a square for a work party, a ring for an outing, coloured by what they are doing (travelling brass,
returning green, camping orange with a little fire, resting grey, exploring violet, working copper), an arrow toward
their next waypoint and the leader's name with the party size. Hovering one shows a tooltip (leader, home town, people,
days out, what they are doing and where they are headed) and a dashed line to their goal (unless it is a hidden town no
one has found). `dispose()` (the window closing) stops the polling and the animation and removes the window listeners.

`TravelOverlay` (`travel.js`) handles `travel` messages: `depart` opens a full-screen modal (a UI window, so you can't
walk about and the mouse is free; Esc can't close it while on the road) with the route on a small map, the journey's
length, a progress bar, the clock racing on and what you are doing (on the road, resting, camping, on a boat); `road`
updates it (`p`, `pos`, `clock`, `doing`); `arrive` moves the player (with the server's `correct`), turns them to face
the town's centre or their bed, shows the summary and keeps the screen up until the chunks around the new place are
loaded and meshed (`World.readyAround`), then fades out. Lightning is not shown while on the road.

## Signs and their lettering (`signs.js`, `signtext.js`, `signedit.js`)

A sign is a block of shape `sign` (`sign`, `menu_board`) with a tile `{type: 'sign', text}`. Its meta: bits 0-1 the way
the lettering faces (N E S W), bit 2 (4) standing on a post, bit 3 (8) hanging from the block above, neither: on the wall
behind it (`shapes.js` `signParts`: the board is always 16 x 10 sixteenths; a wall sign is lettered on its front, the
others on both sides). Generated shops, halls and cafés carry their name or menu; the town's builders word a finished
building's sign ("Name / Since 2031", then the owner's own line from the language model); the player writes their own.

The text reaches the browser in the chunk payload (`chunk.client_tile`: `text`, `cu` - the people of the plot's town,
from `World.plot_culture` - and `glyphs` for the lost age's legends) and with every `blocks` edit; a tile that changes on
its own (`World.update_tile`: words written or worded later) bumps the chunk's version (so no cached payload holds the
old words) and goes out as a `blocks` edit of the same block (`Session._on_tile`). `world.js` keeps it in `c.tiles`.

`SignBoards` (signs.js, `world.signs`) gives every sign with text within `TEXT_CHUNKS` (5) chunks of the camera a layer
of one `DataArrayTexture` (256 x 160, one byte per texel: the ink's coverage; it starts at 32 layers and doubles as
needed, up to 1024) when its chunk is sent to be meshed (`forChunk`), and draws the lettering into it a few signs per frame
(`update`, about 3 ms at most) with a 2D canvas, uploading that layer alone (`addLayerUpdate`). The mesher draws the
sign's board, post or cords and puts the layer and the style on the faces that carry lettering (flag 11: layer in the
tint's red and green, the corner's place in the lettering and the style in its blue) and the style on the rest (flag 12).
The chunk shader lays the ink over the board's own texture before the light (`uSignTex`, `uSignInk`, `uSignBoard`), so
the lettering is lit exactly like the board - dark at night unless a lamp is near - never z-fights and costs no draw call;
glowing styles add their own light (and a halo drawn into the layer) after it, gilt glints in the sun. Up close the
coverage is sharpened about its edge (crisp at any magnification, no mipmaps needed); far off it is box-filtered and
fades to an even tone. New words for a sign that has a layer are drawn again in place. A chunk unloading hands its layers
back at once; one the camera leaves behind is meshed again without them and they cool for 120 frames before reuse.

Styles (`signtext.js` `STYLES`, by `cu`): dark ink on oak (Hearthfolk and anything else), brass on sooty wood (Ironclad),
indigo on sun-bleached wood (Sunvale), letters cut into weathered wood (Frostholm) or into stone-grey wood (Stonewright),
green ink (Verdant), gold leaf on oxblood lacquer (Aurelian), a backlit white panel (Neo-Meridian), rust-red scrawl
(Ashen), neon in pink, cyan, amber or green on black lacquer (the Neon Prefectures, by position), gold on jade (the Elder
Remnant), chalk on a framed slate (any `menu_board`), and the lost age's runes under the site's name cut in limestone
(`glyphs`). `layoutSign` sets the first line (the name) bigger than the rest, word-wraps to the board, picks the largest
size that fits and ends what cannot fit with an ellipsis.

Placing a sign: on a wall it hangs there, on top of a block it stands on a post, under one it hangs from it - both of
the last turned to face you. A blank sign you put up opens the sign editor (`signedit.js`, `{t: 'sign_edit'}`) with the
sign drawn live as you type (`drawSignPreview`); Done sends `{t: 'sign_write', x, y, z, text}` (at most 8 lines of 40
letters, 4 on a sign in the editor). Using your own sign (or a blank one, or any in creative mode) opens it again;
anyone else's is read (`{t: 'read'}`).

To add a style: append to `STYLES` (16 at most: the shader's uniform arrays), map a culture to it in `CULTURE`, and check
it with the probe in testing.md.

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
