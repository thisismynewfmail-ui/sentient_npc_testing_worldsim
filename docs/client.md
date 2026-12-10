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
| `map.js`, `travel.js` | the world map (visited towns, sites, the travel panel, explorers away from home, live, the marker) and the screen while on the road |
| `beacon.js` | the map marker in the world: a beacon over the spot, and its diamond on the compass strip |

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

**Flying** (creative only): a double-press of Space - two presses within 320 ms, timed by the keys themselves
(`Input.doublePressed`, so it works at any frame rate) - takes off; another double-press lands. `Player._flyStep` moves
with the same collision as walking (`moveEntity` without gravity): Space rises, crouch sinks, sprint flies faster
(10.9 / 21.6 blocks a second). Coming down onto the ground lands; so do leaving creative mode, sitting, sleeping, dying,
a respawn and a journey's end (`correct` with `respawn`). The creative badge reads CREATIVE · FLYING meanwhile. The
'input' message carries `fly: true`; the server accepts it only in creative mode (`player.flying`) and never counts a
fall against you in creative mode, so a flight ended in mid-air never hurts. In survival a double-press does nothing.

## Escape: one press, one thing

Escape closes the window on top (the map, the inventory, a conversation, a shop, the journal, the travel screen's map
panel...), or leaves the admin view, or pauses - one of them, never two. The cause of the pause menu popping up after a
single press closed the map: closing a window took the pointer lock back at once, inside the Escape key-down; the
browser then let the lock go again as the key came up (Escape releases the pointer), and the game read the lost lock
as a request to pause. Now:

* `Input` sees Escape first (capture listeners on `window`, so text fields and the chat box count too): `escDown`,
  `escAt`, `escUpAt`, and `escUsed` - whether this press has done its one thing yet.
* `Game.onUIClosed` calls `Input.lockSoon`: with Escape still held, the pointer is taken back only once the key is up
  (or after 4 s if the key-up is never seen).
* The `pause` action (when bound to Escape), the `escape` event (Escape in a text field) and the lost-lock handler each do
  nothing if the press is already used; a lock lost as an echo of a press that closed a window (`Input.escapeEcho`) just
  takes the pointer back. A press that pauses by losing the lock marks itself used, so a key-down that arrives after
  the lock change (some browsers) doesn't close the pause menu again.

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

**The view** (zoom and centre) is kept: in memory (`game.mapView`) the moment the map closes, and on the server with the
player (`{t: 'map_view'}` on closing and a moment after panning or zooming stops; `map_state` brings it back on joining),
so the map opens where you left it - after closing, after a reload, after Save & quit. "Map" on a house or a lot for sale
(`Game.mapMark`) opens it on that place with a red pin (`game.mapPin`, not your marker).

**The marker**: a right-click on the map sets it there (`{t: 'map_marker', x, z}`); a right-click again, anywhere, takes it
away (`{t: 'map_marker', clear: true}`) - the legend line says which. The server answers every client with `marker`. On
the map it is a brass compass-star on a pin with an ember ring breathing round it (`_drawMarker`, in the live layer).
In the world `MarkerBeacon` (`beacon.js`, updated every frame from `Game._frame`) draws a pillar of ember light from the
ground with sparks drifting up it (soft camera-facing quads occluded by the land: an amber haze that reads against a
bright sky, an additive core that glows at night), a brass compass ring turning slowly on the ground (near enough to make
out), and a floating brass compass-star drawn through everything with the distance under it (an HTML label on a small
dark plate edged in brass: metres, then km). The star keeps a readable size at any distance:
`clamp(64 - 9.5 * log10(d), 34, 60)` pixels, turned into a world size from the camera's field of view; the beam widens
with distance, and from afar is never thinner than 9 pixels on screen or shorter than 300 (and a little stronger), so
the pillar still stands out against a bright sky; beyond `FAR` (900 m) it is all drawn that far along the line of sight,
scaled to match, inside the camera's far plane. It stands on the ground once the chunk there is loaded (the top solid block, looking down through
leaves and logs; `_groundY`), before that at the height the world map gives (`marker.y`), easing between the two; it
fades as you come within a few metres; and a brass diamond shows its bearing on the compass strip (at the strip's end,
pointing, when it is behind you). The waypoint block's marker (O) stays blue: the two never look alike.

**Creative mode** (F4): `GET /api/travel` adds `places` - every site of the lost age and the hidden peoples' towns (a
dashed teal ring, the name in italics) - and every place on the map is clickable for the travel panel: a town (visited or
not), a site (a brass emblem by kind: `siteIcon`), a party of explorers (their icon), your marker. The legend says so in
amber, the panel shows a CREATIVE line and an "Arrive at once" checkbox (off by default; the plan is asked for with
`instant=1` and the journey sent with `instant: true`). Survival shows the sites someone has found (`places`), clickable for
what they are, but travel goes only to visited towns.

`TravelOverlay` (`travel.js`) handles `travel` messages: `depart` opens a full-screen modal (a UI window, so you can't
walk about and the mouse is free; Esc can't close it while on the road) with the route on a small map, the journey's
length, a progress bar, the clock racing on and what you are doing (on the road, resting, camping, on a boat); `road`
updates it (`p`, `pos`, `clock`, `doing`); `arrive` moves the player (with the server's `correct`), turns them to face
the town's centre or their bed, shows the summary and keeps the screen up until the chunks around the new place are
loaded and meshed (`World.readyAround`), then fades out. Lightning is not shown while on the road.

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
