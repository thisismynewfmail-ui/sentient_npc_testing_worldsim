# The browser client

Files in `web/js/`. three.js r170 is loaded from `web/lib` through an import map (`three`).

| File | Job |
|---|---|
| `main.js`, `game.js` | boot, menu, the game loop (`Game._frame`), input actions |
| `world.js`, `mesher_worker.js`, `textures.js` | chunk meshes (in workers), the block atlas, the world shader |
| `env.js` | sky, sun, moon, stars, haze, rain and snow, and the light shared by world and people |
| `clouds.js`, `cloudfield.js`, `particles.js`, `emitters.js`, `glow.js`, `biomes.js` | blocky clouds and their shadows, ambient particles, lamp glow, biome colours (weather.md) |
| `entities.js` | NPCs, creatures and items from snapshots: interpolation, models, labels, speech bubbles |
| `sight.js` | lines of sight through the blocks (what hides a face, what does not), for name tags and speech bubbles |
| `person.js`, `skin.js`, `face.js` | people: the jointed blocky body, its painted skin and clothes, the animated face |
| `models.js`, `itemmesh.js` | creatures and held items |
| `ui.js` | the HUD (the vitals dial and its mode buttons, the needs tray, conditions, compass, day wheel and weather, status, notices, hotbar, canister), the window manager, item slots, tooltips |
| `icons.js` | every interface icon (about 145 pictures under some 210 names - `trade` is `scales`, `money` is `coin`... - each a 24 x 24 vector picture served as a CSS class `ri ri-<name>`), and which icon goes with a notice kind, a weather, a season |
| `panels.js`, `settings.js`, `admin.js`, `debug.js` | windows, settings, the overseer's view (F6) and its camera flight, diagnostics (F7) and Full NPC Debug (F10) |
| `map.js`, `mapicons.js`, `travel.js` | the world map (your map: the towns and sites you have found; the travel panel, explorers away from home, live, the marker, the map key and its filter), its pictures (settlement medallions, site plaques, roads by material, rivers...), and the screen while on the road |
| `signs.js`, `signtext.js`, `signedit.js` | the lettering on signs (an atlas layer per sign, drawn in its people's style), its layout, the sign editor |
| `beacon.js` | the map marker in the world: a beacon over the spot, and its compass-star on the compass strip |
| `display.js`, `display_pose.js`, `displaymenu.js` | the NPC Display Stand: the field, its cuffs and light; the pose maths shared with the server; the settings panel |
| `mature.js` | the 18+ notice on the start menu |
| `dialog.js` | questions and messages in the game's own style (`uiConfirm`, `uiAlert`), in place of the browser's `confirm()` and `alert()` |
| `portrait.js`, `selfview.js`, `selfstate.js` | portraits (one shared WebGL renderer, studio-lit): the inventory doll, a conversation's face, the menu's favourite, the canister's faces - and your own live portrait in the HUD: how you are (`selfState`, pure), what just happened to you, its thought bubble |

## The interface (`ui.js`, `icons.js`, `style.css`)

Rust & Bloom's interface is rounded panels of dark enamel bound in brass, round instruments, glossy pill buttons and an
icon for everything, in the game's own materials: brass, copper and rust, verdigris, living green and petal pink, ember
readouts. The colours, frames and controls are CSS variables and classes in `web/css/style.css` (`--frame`, `--panel-bg`,
`.panel`, `.btn`, `.tab`...); `util.js` `panel(title, {icon})` makes a window with its title band, icon, bolts and round
close button.

**Icons** (`icons.js`). Every icon is a 24 x 24 SVG built from a few drawing words (a shape with the ink outline, a flat
fill, an outlined line, a bubble...) and gradients by material (`GRAD`: brass, copper, rust, verdigris, bloom, petal,
ember, steel, glass, blood...). `installIcons()` (once, at boot: `main.js`) turns them into CSS classes, one data URL each,
so an icon is just an element - `icon('food')` makes `<i class="ri ri-food">` - crisp at any size, nothing to load.
`iconUrl(name)` is the same picture for an SVG `<image>` (the dial uses it) or a canvas. `KIND_ICON` / `kindIcon(kind)` give
a notice its icon, `weatherIcon(label, night)` the weather's (the moon on a clear night), `SEASON_ICON` the seasons'. A name
that is not an icon draws the plain `info` disc and logs an error once, so a mistyped name never goes unnoticed. To add
one: write its body into `I` (and, if it needs a new material, a gradient into `GRAD`); `tests/test_hud.py` checks that it
parses and that every icon the code names exists.

**The HUD** (`UI.init`, sized by `UI.layout`). Bottom left, the vitals cluster (`#meters`):

* *the dial*: an inline SVG (`dialSvg`) - a brass bezel with bolts and patina round a dark glass face, and three rings over
  270 degrees, health (outer, coral), blood (middle, crimson) and stamina (inner, ember), each a path with `pathLength="100"`
  whose `stroke-dashoffset` is `100 - value` (eased by CSS); their icons mark where they start. A ring pulses when it is
  low (health under 30%, bleeding, stamina under 15%). In its heart (`.dial-core`) your health in figures - "Blood 87%" or
  "Winded" under it when that matters - and a heart that beats when you are in danger;
* *the mode buttons* on its rim: Live, Overseer (F6) and Creative (F4), lit for the mode you are in, their keys under them;
  with the mouse free (the overseer's view, before the first click) they are buttons (`.hud-click`): Live flies you back
  into your eyes, Overseer out of them, Creative switches creative mode;
* *your purse* under the dial (the amount glows green when it grows, red when it shrinks);
* *the tray* beside it (`.tray`) - no box round it, each part an instrument of its own: your portrait in a brass cameo,
  live and glowing with your mood (below: *your live portrait*); the wellbeing gauge across the top (every need, your health, blood, pain and sickness, weighed,
  drawn from the real numbers - with the mood in a word: Thriving, Content, Getting by, Uneasy, Struggling, Miserable, in
  its own colour, which tints the portrait's glow: `--mood`); and a gauge for each of your six needs - food, water,
  energy, warmth (37 °C is full; colder or hotter empties it), hygiene, bladder. A gauge (`gauge` in `_buildCluster`) is a
  brass medallion with the need's icon and a dark enamel nameplate: the name and the figure on top (a percentage; the
  warmth in degrees) - in clear type, on the plate and never over the coloured fill - and a glass tube under them,
  notched at each quarter, filling red to green and glowing its own colour (`_gauge`); up to three arrows beside the
  figure while it rises or falls (`TREND_S`: the slope over the last six seconds, so the server's rounding is no trend; a
  jump starts the reckoning afresh); a need under a fifth: the medallion glows red, the plate's rim and figure turn coral;
* *the conditions* over the tray (`_conditions`): a chip with an icon for each thing you are going through - pain,
  bleeding, out of breath, shock, dazed, drink, nausea, freezing or overheating, wet, a drawn weapon, seated, asleep,
  God mode, potion effects - the dangerous ones pulsing.

Top: the compass (2 px a degree, its strip moved by a transform; `beacon.js` puts the marker's compass-star on it the same
way) with your heading under the needle, the day wheel (a sky disc that turns with the time of day behind a hill - the sun
up by day, the moon and stars by night) with the time, date, season and the world's speed if it is not x1, and the
weather pod (its icon by day or night, the temperature, wind). Top right: the town, your standing there, what people call
you and a bounty; the creative badge ("CREATIVE · FLYING" in flight); the notices (an icon for each kind). Bottom: the
subtitles, the held item and the hotbar; the capsule canister on the right in creative mode.

*Your live portrait* (`selfview.js`, made by `UI.updatePortrait`, its figure built anew when your clothes or your look
change). The shared portrait renderer (`portrait.js`) draws your character in the cameo frame after frame - at most 30 a
second (`fps`), none while it can't be seen (`active()`: the HUD hidden, the tray folded away in creative mode, left out
of a narrow window), its pixels matching its size on the screen at any HUD scale (`screen`), a three-quarter bust
(`turn`) whose camera follows the head (`track`: seated, a child, someone tall all framed alike, the posture followed
gently so the breathing and the small movements still show), lit as in a studio whatever the world's light. It breathes,
blinks, shifts its weight and fidgets as anyone at rest does, and it shows how you are:

* `selfState(u, wb, prev)` (`selfstate.js`, pure - tests/test_hud.py runs it in Node) turns the HUD message and your
  wellbeing into the figure's state: the face of your strongest feeling (pain; fear when bleeding badly or drowning;
  disgust when sick or filthy; playful, then dreamy when drunk; worried in the cold, uneasy in the heat or out of
  breath; sad when hungry or thirsty; sleepy when tired; worried bursting for the toilet; a hard, set face with a weapon
  drawn) or, beneath it all, your mood's (Thriving happy, Content, Getting by, Uneasy, Struggling sad, Miserable in
  tears) - the face shown keeps its place against a rival only a little stronger (no flicker); the body's feeling
  (`em`: slumped in sadness, tense in fear...), shivering and arms in when cold, hunched in pain; the eyelids (`lids`:
  heavy when tired or drunk, shut asleep or out cold - upright, the head bowed a little, the face still in the frame);
  the breath (`breath`: panting - with the mouth working - when winded, slow and deep asleep); a hand to the forehead
  and a sway when dazed; what troubles you, most first (`why`: each an icon and a word) and the cameo's looks (`fx`);
* what happens shows for a moment (`SelfView.react`): a blow (a flinch - `flinch` on the figure - a pained face, the cameo
  flashing red), healing (relief, a green glow), eating (`bite`: the food from your hotbar to the mouth, chewing) and
  drinking (`sip`), money coming in (a smile), what you say in the chat (the mouth moves: `speak`), and the notices -
  a gift, a birth or a tamed animal (happy), a death (sad), the law or a warning (worried), a discovery (surprise, then
  curiosity), a skill (proud), a fight (angry), creative mode (playful); a stronger moment is never cut short by a weaker;
* it glances the way you turn (your view's turns carry its eyes and head a little that way, then back to you) and looks
  up or down as you do; drunk, its head sways; with the mouse free it looks at the mouse over it (`.hud-look`), and the
  cameo's tooltip says how you are ("You — Content, but hungry, cold");
* a thought bubble beside it shows what troubles you most (that need's or condition's icon), a sleeper's Zz or, when all
  is well, now and then a little sun; the cameo frosts over in the cold, flushes in the heat, turns sickly when you are
  sick, glistens when soaked, dims asleep, goes grey in death and pulses red when your life is in danger.

`UI.dispose()` (the last step of `Game.stop`) stops it and takes the HUD, the tooltip and the drag icon off the page (each
game makes its own).

`UI.layout` (on every resize) scales the whole HUD (`--hs`, used with the CSS `scale` property) so the cluster and the
hotbar never meet; where the full cluster would be under 0.8 of its size, the tray leaves your portrait out
(`#hud.compact`) so the needs keep their names and figures as large as can be - 11 px figures and 8.5 px names on a
1280 x 720 screen - and the portrait is drawn as soon as there is room for it again.

**F4: creative mode** (`UI.setCreative`). The HUD takes the class `creative`: the tray folds away into the dial (a CSS
transition of its transform and opacity, the needs going one after another), the rings draw back (`stroke-dashoffset`
100), the dial's face turns over (a 3D flip) to its bloom with a ring of petals turning round it, the Creative button
lights and a card says so (`modeCard`). Back in survival the tray unfolds and the needs come back one by one
(`.tray.unfold`). The trends start afresh either way.

**F6: the overseer's view** (`admin.js`). `Admin.active` is whether you are in the view; `Admin.camOn` whether its camera is
the one drawn - also while it flies between the view and your eyes (`game.js` renders, lights and labels the world from
`admin.camera` while `camOn`, and the beacon, the waypoint marker and the chains' hands follow it). Going in, the camera
flies from your eyes (`fly`, `FLY_IN` 1.05 s of game frames) along a gentle arc to the overseer's place - behind and above
you, looking the way you looked - with an eased position, a slerped turn and its field of view narrowing to 55 degrees,
while the cutaway sinks from the sky to its level (`cutAt()`: the floors above you peel away; people above it are hidden)
and the arm in your hand drops out of sight (`armDrop()`, read by `player.js`). Going back (`FLY_OUT` 0.9 s) it flies into
your eyes wherever they are now - you can already look about - and lands exactly there. F6 in mid-flight turns the flight
round from wherever the camera is. The HUD goes with it: the first-person parts (crosshair, compass, hotbar...) tuck
themselves away, the tool palette, the time bar (with the Sims-like speed buttons: pause, x1, x5, x20, x60) and the
banner slide in, the iris of the view turns once (`#viewshift`, a brass aperture) and a card names the view
(`UI.setOverseer`).

**Windows.** Every window opens with a small spring (`.win`), its title icon and its tabs' icons; buttons carry the icon
of what they do. The 18+ notice, the menu (the Rust & Bloom emblem and buttons), the New World screen, the pause menu,
the death screen, the travel screen, the Display Stand's panel and the F7 diagnostics are all in the same style. A
question (delete a world, quit, reset the settings, kill someone from the overseer's view) or a message (a world that
would not start) is a card of its own over a dimmed screen (`dialog.js`: `await uiConfirm(text, {title, ok, danger,
icon})` is true or false, `uiAlert` resolves once read): Enter answers yes, Escape or a click beside it no, and while it is
up every key goes to it alone (a window-level capture listener) - Escape never also closes the window behind it.

## Smooth movement (`entities.js`)

Snapshots arrive at 10 Hz carrying the server's `tick`. Positions are stamped with server time
(`tick * 0.05`), not arrival time. A render clock (`rt`) runs a little behind the newest server time; the margin is a
jitter buffer that grows with how unevenly packets arrive (0.12-0.4 s) and the clock speeds up or slows
down gently to hold it.

* **The server's rate.** The server's game time does not always run at real speed: with many people about (or on a
  slower machine) its ticks take longer than 50 ms and the game runs at, say, 85%. `_clock` learns that rate as well
  as the offset, from the fastest deliveries: local time minus server time has a lower edge that is a straight line,
  and its slope is how much slower the server runs (`drift`, `rate = 1 - drift`, kept within 0.5-1.1): from the fastest
  delivery of the older and of the newer half of the last 6 s, learnt over about a second of time (a clump of packets
  read after a long frame counts once, and a delivery that comes over 0.4 s late teaches nothing). The edge's height is
  the fastest delivery of the last second carried forward along it; it follows deliveries that come later only slowly
  (12% a packet). A step in that edge is not a new rate: the game thread held up for over half a second (a long save, a
  fast-travel arrival) loses that time for good, so when every delivery of over half a second comes more than 0.4 s
  later (or earlier) than the clock's course, the clock goes with it at once and the rate is learnt afresh from the
  deliveries since (the one learnt so far is kept meanwhile). The same happens when deliveries come late for a while
  (a busy browser) and then are back on time. (Taken over the window, a 3 s stall read as a server at 40-55%: everyone
  walked in slow motion for seconds afterwards, then the clock jumped.) `serverNow(now)` is the server time the
  freshest delivery would carry now, and `_tickClock` advances `rt` at that rate. (It used to advance at real speed:
  with the server at 85-87% it ran into the extrapolation cap and sat there - 46-82% of frames - so everyone was pushed
  ahead, frozen until the next packet, then hurried on: stop-and-go, legs still.)
* **The clock step.** Each frame `rt` moves on by the frame's real time (all of it, up to 2 s: a long frame - a busy
  browser - is not followed by a hurry to catch up) times the rate, plus a share
  (`1 - e^(-2.5 dt)`) of the way to its target, both taken at this moment and kept within 0.6-1.6x the rate. (The error
  used to be measured against where the clock was a frame ago: after a long frame - a busy browser - it overshot by
  a lot and then crawled, a swing in everyone's speed.) Past the newest snapshot (a late one) it slows down into the
  cap (`EXTRAP`, 0.2 s) rather than run into it and stop dead.
* **Between and past snapshots.** People and animals are interpolated along straight steps; past the newest snapshot
  they carry on along the last step (at most `EXTRAP`). When a new snapshot says something else about a moment
  already drawn (it came late and the entity was carried on past it), the difference is not jumped at once but blended
  out over 0.08 s (`_place`, `corr`): nobody snaps sideways or back. Teleports (more than 4 m in one step) snap.
* **The gait follows what is drawn.** `e.speed` - what drives the walk and run cycle (`person.js`: moving above 0.25 m/s,
  running above 3.2) - is the ground speed actually drawn this frame, smoothed over 0.12 s (more than 10 m/s is a jump, not a step - but a
  runner over a long frame is still running). Legs move when, and as fast
  as, the body does: nobody slides along with still legs, nobody walks on the spot. (It used to come from the
  snapshot step speed, which read 0 at the extrapolation cap while the body still jumped on.) A person far off (over
  36 m) or out of view (not within 4 m) is posed only every third or fourth frame - with all the time gone since they
  were last posed, so their walk cycle keeps pace with their body.
* **Models a few per frame.** A new person's model (and a rebuild for a changed look, the Skinnier option, an animal's
  winter coat) is built in the frame loop (`_modelFor`), nearest first, until 8 ms of the frame are spent (at least one
  a frame); until then a person whose look changed keeps the old body. (Thirty looks arrive in one `npc_app` answer;
  building them all there and then made 40-50 ms frames.)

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
  height, smoothing, skirts, look-at with head and eye limits, the face, hair and cape sway. A portrait may also give
  `lids` (0..1: the eyelids - shut below 0.3 without lying down), `flinch` (0..1: the head jerks back, the shoulders
  come up), `breath` ([rate, depth]: the breathing's own phase, so panting or a sleeper's slow breath never jumps) and
  the close-up poses `bite` (food to the mouth and down) and `sip` (the drink raised, the head tipped back) - none of
  them used by the world's people, who move as before.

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
* F6 - the overseer's (admin) view: a free camera and the admin tools, reached by a camera flight out of your eyes and
  back (see "The interface"); click a person to inspect them (also F2). The NPC panel has God mode and **Pause meters**
  side by side.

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
(`Player.hold_full`), the HUD folds the needs away into the dial (see "The interface"), shows a CREATIVE badge, and the
capsule canister appears on the right
(`UI.updateCanister`: up to six glass capsules, each with a still portrait drawn once by the shared portrait
renderer; the chosen one is highlighted). Page Up / Page Down (`capsule_prev` / `capsule_next`, rebindable)
move the choice (`Game.capSel`); J (shared with the journal; in creative mode it is the capsule key) catches the
person under the crosshair (`{t: 'capsule', op: 'capture', id}`) or, if nobody is targeted, sets the chosen one
down at the block face you look at (`op: 'release'` with their `id`, like placing a block). `capsule_in` / `capsule_out` effects draw a glowing sphere streaking into you or bursting open.

**Flying** (creative only): a double-press of Space - two presses within 320 ms, timed by the keys themselves
(`Input.doublePressed`, so it works at any frame rate) - takes off; another double-press lands. `Player._flyStep` moves
with the same collision as walking (`moveEntity` without gravity): Space rises, crouch sinks, sprint flies faster
(10.9 / 21.6 blocks a second). Coming down onto the ground lands; so do leaving creative mode, sitting, sleeping, dying,
a respawn and a journey's end (`correct` with `respawn`). The creative badge reads CREATIVE · FLYING meanwhile
(`UI.setFlying`). The
'input' message carries `fly: true`; the server accepts it only in creative mode (`player.flying`) and never counts a
fall against you in creative mode, so a flight ended in mid-air never hurts. In survival a double-press does nothing.

## The NPC Display Stand (`display.js`, `display_pose.js`, `displaymenu.js`)

The stand is a block of shape `plate` (a 3/16 slab in `shapes.js`, collision identical to the server's; the mesher draws
the plate with its own textures - `display_top`, `display_side`, and the glowing emitter on the `front` slot only, never the
underside). Its tile `{type: 'display', v, occ, name, since, cool, cfg}` comes with the chunk payload and every `blocks`
edit; live changes come as `display_state` (no re-mesh). `DisplayFields` (`game.displays`) keeps one entry per stand
(`stands`, keyed 'x,y,z'): a payload's tile and a `display_state` are compared by the cfg version `v` and the newer always
wins, so a chunk still loading never undoes a change made a moment ago. Visuals are built within 64 m of the camera,
reduced past 48 m (the plate's glow and the sheath only) and gone past 72 m; each stand updates in its own try/catch.

* **The field** (when someone is held): the column (a shader: drifting noise, a fresnel rim, scan lines, the field
  colour and glow, the frosted veil, a flare ripple when they struggle), two broken rings turning with the body, the cuffs
  at wrists and ankles (and the waist band) placed every frame from the person's own joints, tethers of light from the cuffs
  to the rings, motes, sparks where a cuff jerks, the field's light on the person (`model.lightF`: they are seen at night),
  the hum. Effects: `display_in` (a beam, the column growing, the cuffs snapping shut), `display_out` (collapse, ring
  shock, sparks), `display_break` (crackle, sparks, a dim-out) and `display_tamper` (sparks toward the rescuer).
* **No strobe** (photosensitivity): the column's throb is a +/-22 % swell of at most 2 Hz (`pulseRate`, quickening with
  the occupant's fear), integrated as a phase so a rate change never jumps; a field recovering after a rescue dims and
  swells smoothly (`flickerAt`: at most two eased dips a second, never a fresh random brightness per frame). Tested.
* **The sheath**: someone held underdressed (snapshot `disp.sh`) is covered by an opaque sheath of the field's light from
  the shoulders to the knees. It belongs to the person, not the stand: it is drawn wherever their body is drawn, at any
  distance and whatever the stand's level of detail, and if it cannot be built their body is not drawn that frame; it
  never grows in from nothing. Their NPC menu portrait shows the field's light instead of their body.
* **The body** (`entities.js` calls `displays.place(e, st, dt)` right after placing a held person): the yaw is the newest
  snapshot's yaw carried forward on the render clock by the field's turn rate (`yawAt(yaw, w, t, rt)`, clamped to a
  second), so every browser draws the same turn for the same server instant; x/z are the stand's centre, the float bob
  (`bobAt`, at most 6 cm) and the tilt about the hips are applied to the model. `person.js` calls `displayPose` after the
  emotion layer: arms held out by the cuffs (`shLZ = -(0.20 + arm*2.40)`, signs in the file's header), legs by
  `legEff * 0.5`, thighs forward by the hip bend, the torso leaning back against them; the person's own state on top -
  a struggle pulls against the cuffs (`sg`, swing rates by mode), a flinch when the flare jumps (`fl`), sagging limp
  (`sa`), the head bowed, lifted, lolling or thrashing by mode, eyes shut or half-lidded (`ey`), a tremble with fear or
  strain past half. It poses from what the field really holds (`disp.cur`, the server's ramped and room-limited values),
  not from the settings, so a late joiner or a room limit never shows a pose the person isn't in; this browser's own panel
  previews its change at once (`model.dispPreview`) until the field's values catch up. The envelope (`envelope`, `legEff`)
  is applied to whatever arrives - junk, presets, struggles: hip -20..45 degrees, tilt within 20, legs drawn in as the hips
  bend or the body reclines. Guards in `person.js` keep a held body from crouching, sitting, planting its feet or holding
  an item.
* **The panel** (`displaymenu.js`, from `display_open`: right-click, E or X on the plate, or "Field settings" in a held
  person's menu): docked right, the world in view; who is held and for how long (in game time), their activity, a live
  Comfort meter computed with `display_pose.strain` on the values the room allows (`lim`) and the occupant's body factor
  (`pf`, sent with `display_open` and every `display_state`); every setting with its range and unit (`data-k` on each
  control), sent at most every 160 ms while dragging and once more on release (`display_cfg` with `final`); presets
  (built-in and up to 12 of your own), Face me, Reset, Release (a second click within 3 s). A control being dragged is never
  overwritten by another browser's echo. Escape closes it (from a slider or the name box too); it closes itself 9 m away,
  when the stand goes or when you die; closing sends `display_close`.
* **J at a stand** (`Game._capsule`): the crosshair's person first (catch them), then the stand under the crosshair - with
  a capsule chosen, `{t: 'capsule', op: 'display', x, y, z, id}`; with an empty canister and someone held, catch them -
  then the old paths. An empty canister at an empty stand is a notice in the browser.

`display_pose.js` is pure (no imports): the cfg table and `cleanCfg` (bit for bit `display_cfg.clean_cfg`, the rounding rule
`floor(v*10^d + 0.5)/10^d` included), `strain`, `comfortWord`, `limited`, the envelope, `displayPose`, `yawAt`, `bobAt`,
`pulseRate`, `flickerAt` - all run in Node by `tests/test_display_stand.py` against the Python.

## The 18+ notice (`mature.js`)

The first time the start menu opens in a browser, a card over it says the game is for adults: violence, injury and death;
captivity and restraint; psychological distress - and that there is no sexual content; Strong language is a setting
(Settings > Gameplay). Continue, Play and both Create world buttons show it first (`showMatureNotice` with what to do on
accepting); **I am 18 or older - continue** stores `localStorage.sentient_mature_ok = '1'` and goes on; **Leave** leaves
the card saying "You can close this tab now." `Boot.startGame()` itself is not gated, so programmatic starts work. Both
joins send `{t: 'join', mature: matureAck()}`; with the Strong language setting this turns on the rougher variants of the
stand's lines (npc-mind.md). Browser harnesses accept it in an init script (testing.md).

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
something changes) and a live layer on a second canvas over it (`drawFx`, every frame while the map is open). It is
your map: outside creative mode it shows only what you have found (`_mapTowns`) - on opening it asks `GET /api/travel`
for the towns on it (`discovered`: those you have been to or come within sight of, and the hidden peoples' towns anyone
has found - see travel.md) and the sites (`places`: those explorers have found and those you have come upon); a town
you have not found is not drawn, has no realm disc, no name, nothing to click or hover. A town or site found while the
map is open comes at once (`map_found`). Explorers away from home are always shown. The towns you have visited
(`visited`, `here`) get a gold waystone ring and a bold name, the one you are in "you are here". Clicking a town (a click is a press and release that did not drag) selects it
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
fades as you come within a few metres; and its brass compass-star (the `marker` icon) shows its bearing on the compass
strip (at the strip's end, an arrow pointing, when it is behind you). The waypoint block's marker (O) stays blue: the two never look alike.

**Creative mode** (F4): every town is on the map, and `GET /api/travel` adds to `places` every site of the lost age and
the hidden peoples' towns (a dashed teal ring, the name in italics) - and every place on the map is clickable for the
travel panel: a town (visited or not), a site (a brass plaque by kind: `mapicons.js drawSite`), a party of explorers
(their icon), your marker. The legend says so in
green, the panel shows a CREATIVE line and an "Arrive at once" checkbox (off by default; the plan is asked for with
`instant=1` and the journey sent with `instant: true`). Survival shows the sites someone has found (`places`), clickable for
what they are, but travel goes only to visited towns.

**Its pictures and the key** (`mapicons.js`). Everything on the map is drawn by `mapicons.js`: each kind of settlement as
an enamel medallion with its own pictogram (`TOWN_KINDS`: metropolis, city, town, village, hamlet, fortress, monastery,
mining, fishing, farm and industrial towns, camps and ruins) ringed in its realm's colour, grey and cracked when ruined,
teal and dashed when hidden, with a waystone ring of gold round the towns you have visited; the land a town holds as a
soft disc of its colour; the sites of the lost age as diamond plaques (`SITE_KINDS`); roads by what they are made of
(`ROAD_KINDS`: a highway of dark asphalt with a dashed line, a cobbled road, a gravel road, a dashed dirt track - all of
one material drawn layer by layer so crossings join); rivers by their width; your journey (marching dashes, red when
refused); you as an arrow with the cone of your view; your marker, a pin, people, companions, animals and hostile
creatures, explorers by kind and state; a compass rose, a faint grid and a scale bar of round lengths. The **map key** at
the bottom left (`MapWindow._buildKey`, folding, its tab kept in `localStorage`) has five tabs - towns (and the marks
on a settlement: visited, hidden, ruined), places (sites, you and your marks), routes (roads by material, rivers, your
journey), life (people and creatures near you, explorers by kind and by what they are doing), realms (the known realms and
their colours) - and draws every entry with the same functions, so it always shows exactly what the map does; a
right-click over it is a right-click on the map. Every entry is a switch with a count beside it (`_keyState`, from
`_counts`: how many are on your map - "2/5" when the filter shows two of five - and for roads and rivers how long they
are). A click shows only that kind (`_toggle`: the filter `game.mapFilter`, a set of values for each of town, mark,
realm, site, line, life, exp, state - kept while you play): towns, sites, people and explorers of the kinds chosen, the
rest hidden (`_passTown`, `_passSite`, `_passLife`, `_passExp`: within towns the kinds, marks and realms chosen each
narrow it); roads and rivers are filtered on their own (`_passLine`), so choosing a kind of town leaves the land's roads
drawn. More clicks add more kinds, a double-click shows a kind alone; the filter's chips sit under the tabs (each takes
its kind away again) with "Show all", a dot marks a tab with a choice in it, and the folded key's head says "filtered".
Hovering an entry makes every such place on your map glow (`_drawKeyHover`: `drawHalo`, `drawLineGlow` for roads and
rivers - hidden by the filter or not, a preview); an entry the filter hides is dimmed, one with none on your map faded
and inert. "You", "your marker", "a house or lot", "in your address book" and "chosen to travel to" centre the map on
them. The info line counts the towns on your map, and while the filter is on how many places it shows.

**The address book** (`MapWindow._buildBook`, above the key and as wide: the two share the left column `.mapside`, under
the compass rose, the book giving way first when room is short and scrolling). Every place you bookmark is listed,
newest first (`game.bookmarks`, kept by the server: travel.md): its own picture (`_placeIcon`), its name and a line about
it (`_bookLine`: a town's kind, realm and whether you have visited it, a site's kind, a spot's coordinates - and how far
from you, kept up to date as you go; "not on your map yet" for one kept in creative mode), a compass when you can travel
there, an x to take it out. A click is a click on the place on the map (`_openBook`: centred, its travel panel open; a
kept spot sets your marker there again and opens the marker's panel); hovering one makes it glow on the map; it folds like
the key (kept in `localStorage`). The **Bookmark** toggle is in the travel panel, under the place's name and what it is
(`_bmToggle`): "Bookmark" - in the address book - "Bookmarked"; a town, a site, your marker (kept as a spot named after
the nearest town on your map: "Spot near Kettenwerk") - a party of explorers moves on and has none. The server's answer
(`bookmarks`) lists the book again and redraws the panel (`onBookmarks`). On the map a bookmarked town or site wears a
pink ribbon (`drawBookmarkTab`) and a kept spot is a brass stud with its ribbon and name (`drawSpot`). Round buttons at the bottom right zoom and
centre on you or your marker; when the travel panel reaches down to them (a long journey on a small screen) they step
aside to its left (`_fitZoom`, run by a `ResizeObserver` on the panel, the map and the buttons). Both canvases are drawn
at the screen's pixel ratio. To add a kind: its pictogram in
`TOWN_GLYPH` / `SITE_GLYPH` and its line in the kinds' list (`tests/test_hud.py` checks every kind the world can make).

`TravelOverlay` (`travel.js`) handles `travel` messages: `depart` opens a full-screen modal (a UI window, so you can't
walk about and the mouse is free; Esc can't close it while on the road) with the route on a small map, the journey's
length, a progress bar, the clock racing on and what you are doing (on the road, resting, camping, on a boat); `road`
updates it (`p`, `pos`, `clock`, `doing`); `arrive` moves the player (with the server's `correct`), turns them to face
the town's centre or their bed, shows the summary and keeps the screen up until the chunks around the new place are
loaded and meshed (`World.readyAround`), then fades out. Lightning is not shown while on the road.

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

Dropped items are entities in the `ents` snapshots (with `v`, their velocity in blocks/s, while they fly or slide;
on the server `ItemEntity.step` falls them under gravity 22 and sets them down on the top of what they hit, a slab's or
a step's included, in the tick they hit it): one missing from a snapshot leaves the map and the scene
(`Entities.forget`: out of the map and the group first, the model freed afterwards and guarded - a model that fails to
free can't keep it drawn, nor stop the next ones going), and a `pickup` message takes it away at once. Items are not
picked by the crosshair (`Entities.pick` skips them): they are walked over, never clicked, and must not stand between
you and the block you are aiming at. With no room in the pack an item stays where it is and the server says the pack
is full (at most every 30 s); part of a stack that fits is taken and the inventory is sent.

A thrown or dropped thing moves smoothly (`Entities._itemAt`): between snapshots along a monotone cubic curve per axis
through them (Fritsch-Carlson slopes: the curve never rises while the snapshots fall and never steps back while they
go forward; at the top of a throw the slope is zero; where it lands it comes in at its falling speed and leaves at
rest); past the newest snapshot it flies on with the snapshot's `v` (the server's drag, gravity 22 taken off before each
50 ms step) down to the ground (the tops of the blocks it would land on: `sentient/sim/entities.py _solid`, `_top`) for
at most 0.3 s; a thing at rest (no `v`) stays put. (Straight 10 Hz steps, a height held
while extrapolating and a snap back at the next snapshot made items shudder down.) An item is not shown before the
render clock reaches its first snapshot: something thrown by someone else used to hang where it left their hand for
the length of the jitter buffer, then fall.

Q (or Shift+Q) does not wait for the server: `player.js` calls `Entities.predictDrop`, and the item leaves the hand at
once, flying the way the server will throw it (`session.py _throw`: from the hand, 4.5 m/s forward and 2.5 up) in the
server's own 50 ms steps (`ItemSim`, a copy of `ItemEntity.step` and `_landing`: down on the top of what it hits, a
slab's too), drawn
between its last two steps. When the server's item turns up in a snapshot (the same kind, first seen within 2.5 m of
where the throw started, within 20 snapshots of the key) it takes over the prediction's place: it is drawn on the predicted flight until
both have come to rest - the server's on the delayed render clock - then slides over to the server's place in 0.2 s
(the server's is the truth: pickup, NPCs seeing it). A prediction nobody claims (nothing was dropped after all) goes
after 15 snapshots (1.5 s of server time; 8 s if none come). The wait is counted in snapshots, not seconds: a browser
stalled for a second or two receives nothing meanwhile, and on the clock alone it gave the drop up just before the server's
item came in, which was then thrown a second time from the hand. (Before, the item appeared 0.3-0.6 s after the key - the jitter buffer plus the round trip - hanging at
the hand before it fell.)

Messages the browser cannot parse are logged (`Link`, at most every 10 s) - the server never sends a bare NaN or
Infinity (`net/websocket.py dumps` writes them as null): a lost `ents` snapshot would leave every person, animal and
item on screen where it was.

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
Subtitles" in Settings > Gameplay > Display, `gameplay.subtitles`; every line goes through `UI.say`) - heard, so
also through walls.

**Name tags and speech bubbles** (`Entities._labels`, DOM elements in `#labels`, placed over the head each frame) are
for people only: animals, monsters and things on the ground carry none (look at one to read its name under the
crosshair; F7 and F10 show creature information). Name tags show within 14 m (`gameplay.show_names`; party members
in green, anyone marked hostile in red, a star for your favourite), speech bubbles within 28 m - and both only while the camera can
see the person's head. `Entities._seen` tests two lines through the blocks, to the top of the head and to the mouth
(taken from the model's head joint, so a sitting, kneeling or lying person is looked at where their head really is),
and the person is seen if either is clear. `sight.js` `lineClear` walks the cells along the line (Amanatides & Woo):

* opaque cubes and work stations hide the whole cell; so does a paper screen (a cut-out texture painted opaque), and
  so do leaves (cut-out, but drawn as a mass: a hedge or a crown of leaves hides whoever is behind it);
* glass of every kind, window frames, ice, grates and crystal (cut-out or blended cubes), water, iron bars,
  ladders, scaffolding, torches, lamps, candles, chains, signs, paintings, banners, vines, flowers, crops and potted
  plants never hide a face;
* everything else (slabs, stairs, doors, fences, walls, gates, beds, chests, tables, chairs, benches, carpets, snow,
  floodgates, cactus, lava...) hides only where its boxes are (`visualBoxes`): a half slab under the line or an open
  door beside it hides nothing, a closed door does, the window in the upper half of a glass door does not, nor the
  window of a wooden or dark door (its frame does), and a
  fence (1.5 high) hides a child's face but not a grown-up's;
* nothing loaded counts as clear, the cell the camera is in is skipped, and in the admin view nothing above the
  cutaway (which is not drawn) hides anyone.

Each person's line of sight is tested again about four times a second (each at their own moment, so the tests spread
over the frames; a 28-block line costs a few microseconds) and at once when they come back into view or the camera
jumps (respawn, a teleport, fast travel); the tag and bubble fade in and out over 150 ms so an edge going by does not
make them flicker. Name tags follow the same rule at any distance: nobody's name shows through a wall.
The person you are talking to follows the same rule: their words are in the conversation window anyway.

To add a block that looks see-through but is not (a cut-out texture painted opaque all over) put its name in
`SOLID_CUTOUT` in `sight.js`; a new small decorative shape goes in `DECOR`; a new partial shape needs nothing (its
`visualBoxes` are used). Run `tests/test_labels.py`.

## People's looks

`npc_look` / `npc_app` messages carry a person's appearance; `Entities._setApp` rebuilds the model only when it
really differs from the one already shown (a rebuild restarts their animation).

## Nothing stays stuck on screen

`UI.closeAll` closes every window on its own (one failing can't stop the rest), hides the tooltip and cancels a
drag; `UI.tick` (every frame) hides a tooltip whose element has gone and drops a drag whose window closed; a
conversation window closes itself when its person dies, vanishes or walks off; and leaving a world shuts the
debug views down completely (`Debug.shutdown`: the F10 overlay, its labels and scan lines).

## The New World screen (`menu.js` `newForm`)

Built from the server's description of the world options (`GET /api/world_options`, `sentient/world/options.py schema()`):
sections (World, Land, Age, Settlements and sites, You), a short description under every option (and under the chosen
terrain or era), sliders that name their setting ("Mostly sea · 50%"), checkbox grids for the kinds of settlement and of
lost-age site, and an Advanced fold (`Show advanced options`) for the less common ones. On the right: a sketch of the land
for the seed and options (`GET /api/preview.png?seed=&size=&opts=`, redrawn half a second after a change; the seed field
starts with a random number so the sketch and the world agree), and what creating it will take (`SIZES`: time, memory, disk,
towns). The favourite person steps aside while it is open. `POST /api/new` sends `world: {...}` with the options. The Load
list shows each world's type and size. If the server cannot describe the options, the old short form is shown.

Name tags, speech bubbles and the entities themselves (`entities.js`):

* `Entities._remove` takes everything of an entity away whatever happens on the way (a model whose `dispose()`
  throws is still taken out of the scene, its tag and bubble still go), and an entity gone from a snapshot leaves the
  list before it is removed. (The walking dead, skeletons, ghouls and night stalkers are person models inside a
  creature: `CreatureModel.dispose` called `dispose()` on their heads' material array and threw. That one throw left
  every entity after it in the list for good - ghost items, frozen animals and people with their tags - and on
  leaving the world it stopped `clear()`, so their tags stayed on the screen over the menu and the next game.)
* each entity's frame runs on its own (`Entities.update` -> `_step`, `_labels`, each guarded): one that fails is
  reported once (`Entities._fail`) and shows nothing until it works again; a model that cannot be built is tried
  again only every few seconds;
* every frame ends with a sweep: a tag or bubble not placed this frame is hidden, so nothing can stay where it was
  drawn last;
* with no snapshot for 3 s (connection lost, server stopped) no tags or bubbles show;
* leaving a world (`Entities.clear`) and the server's clock going back (another world - or the same one - loaded
  under a running game) forget everything: entities, appearances and pending requests, speech (ids repeat from world
  to world: "n12" is someone in every world). There is one `#labels` layer: a new game removes any left by another;
* one game at a time: `Boot.startGame` does nothing while a game is starting or running (a double click on
  Continue started two games side by side, the hidden one drawing its tags fixed on the screen and never stopped).

## Leaving a world

"Save & quit to menu" (`Game.quitToMenu`) shows "Saving the world...", waits for the server's reply (sent once
the save is on disk) but never more than 45 s, then tears the game down step by step (`Game.stop`: each step
guarded, so one failure can't leave the game half-closed and the menu never shown) and returns to the menu.
A second click while saving does nothing.
