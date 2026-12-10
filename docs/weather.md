# Weather and the look of the world

The weather is simulated on the server and drawn in the browser. The server decides what the sky does (air
masses, fronts, cyclones, clouds, rain, snow, wind) and what that leaves on the ground (snow depth, wet ground,
frost and ice); the browser draws the sky, the clouds, rain and snow, haze, the snow cover and wet look on the
blocks, biome colours, ambient particles and lamp glow.

| File | Job |
|---|---|
| `sentient/sim/weather.py` | the weather grid, snow / wetness / frost per cell, laying and melting snow and ice in the loaded chunks and in chunks as they arrive, `weather.json` |
| `web/js/env.js` | per frame: sky, sun, moon, stars, light, haze and fog, rain and snow particles; feeds clouds, particles and glow |
| `web/js/world.js` | the chunk shader: biome colours and seasons, snow cover, wet ground, cloud shadows, haze; reads the `BIOM` trailer |
| `web/js/mesher_worker.js` | per vertex: biome look blended across borders, whether the sky reaches it; emitter lists per chunk |
| `web/js/biomes.js` | the look of every biome (grass, foliage and water tints, seasonal response, snow factor) |
| `web/js/cloudfield.js`, `web/js/clouds.js` | the cloud field shared by clouds and cloud shadows; the instanced blocky clouds |
| `web/js/skyshade.js` | the colour of the sky in a direction, shared by the sky dome and the clouds |
| `web/js/particles.js`, `web/js/emitters.js` | falling leaves and petals, steam, smoke, embers, fireflies |
| `web/js/glow.js` | halos round lamps at dusk and night |
| `web/js/shadows.js` | sun shadows for chunk meshes (a setting, off by default) |

## How it works

### The weather grid (`Weather.update`)

Cells of 128 blocks (`Weather.cell`; worlds over 8192 blocks keep a 64 x 64 grid of larger cells, so an update stays
cheap) carry temperature, humidity, pressure, cloud, precipitation, wind and fronts. Every 2 s of
real time (`step`) the grid advances by that much game time: air masses drift with the prevailing winds and
imprint warm / cold / wet / dry anomalies, cyclones lower the pressure and spin the wind, fronts form on steep
temperature gradients, and lift (fronts, lows, wind up mountains, warm afternoons) turns humidity into cloud and
precipitation. `sample(x, z)` interpolates the grid; it falls as snow below 0.5 C, sleet below 2 C, rain above.
An admin override (`weather_set`: clear, overcast, fog, rain, snow, storm, blizzard, auto) forces the sky for a
while; `depth` and `wet` in the same message lay snow or wet the ground everywhere at once.

The API the people use is unchanged: `sample`, `state(pos)` (adds `label`, and now `snow`, `wet` and `snowf`),
`describe`, `env_at(pos)` (`temp_c`, `wet`, `raining`, `sheltered`, `storm`) and the `override` attribute.
`env_at` counts any roof as shelter now - opaque blocks and solid flat blocks that let light through (glass,
slabs, stairs), so people under a roof of stairs no longer get rained on.

### What the weather leaves on the ground (`Weather._ground`)

Each cell also keeps, in game hours (50 game seconds):

* **snow depth** in layers (eighths of a block): grows while it snows, `1.8 x precip` an hour at -1 C and
  colder, less in wet snow near zero, a little in sleet; shrinks above 0.3 C, faster the warmer, faster in sun and
  in rain; 0..8;
* **wetness** 0..1: rain and melting snow wet the ground; sun, warmth and wind dry it (slowly in frost);
* **frost**: degree-hours below -1 C, thawing above 0.5 C (0..3); still water freezes over where it is high.

A new world (or one saved without `weather.json`) is spun up from its climate: cells colder than -1 C start with
snow and frost (`_spin_up`).

### Laying snow (`Weather._lay_snow`, `sync_chunk`)

Snow blocks follow the regional depth, column by column, by a fixed threshold per column (`snow_threshold`: value
noise on an 8-block lattice plus a little per-column jitter, 0.15..1.0 layers). A column carries snow when

    depth x biome snow factor x altitude factor >= threshold

and then `1 + int(that - threshold)` layers, up to the biome's deepest (3, or 4 in cold lands). So as the depth
grows the cover spreads evenly in patches over the whole land, is complete past about one layer, and deepens
after; as it shrinks the snow goes the same way. Rules:

* only on the top block of a column - where the sky reaches, never inside a building - and only on a flat full top
  (ground, roofs, rock, glass); stairs, slabs, fences and lamps hold none;
* snow something is built over goes: under anything that keeps the sky off (`ROOF`: a roof, the next storey, a block
  set on it - builders lay floors first and roofs last) at once, the next tick (`_on_block` notes the column, `_lay_snow`
  sees to it); under anything else (leaves grown over it, a fence) once the snow there melts. Every sync also looks
  for such snow (`_orphans`: a quick count of the chunk's snow against the snow on top of its columns first), so a
  building replayed into a chunk, or an older save with snow inside its houses, is cleared too;
* the first snow is a visible layer (meta 1); meta 0 (a hairline) is only laid by version-1 world generation;
* on leaves a thin layer only (meta 1) - white caps on the trees and bushes;
* wild ground cover (grass, ferns, flowers, leaf litter...) goes under the snow and comes back when it melts: the
  snow block keeps what it buried in a `buried` tile (with the flower's own tile and genes). A flower someone planted
  keeps its growth entry while it is under (`Interact._grow_step`), so it breeds again once it is back. Dig the snow
  away (or what it lies on) and what it buried drops as if dug itself (`session.buried_drops`); place a block into the
  snow cell and a flower with genes of its own under it drops instead of being lost (`Session._knock_out` - the same for
  such a flower standing in the open); the `buried` tile never stays on a block that replaces the snow (`World.set`);
* hot lands never (factor 0: desert, savanna, jungle, badlands, tropical beach, bamboo forest), cold lands more
  (taiga 1.3, snowy taiga / tundra / snowy peaks 1.5), up high more (x1.5 above y 110);
* snow the world generator laid never melts (`PERM_ALWAYS`, `PERM_HIGH`: the snowy lands, and high ground);
* still water (source blocks) freezes to ice where the frost passes `ice_threshold`; that ice (meta 1) thaws again
  (also where water has since run over it). Ice the generator or a player placed (meta 0) is never touched;
* never round a body: water someone or something is in (the player, a person, an animal, a fish) stays open, and so
  does the surface over anyone who breathes air swimming under it (`UNDER_ICE` blocks down); it freezes once they have
  gone (`_bodies`, `_in_the_way`; the chunk is looked at again after the usual pause);
* the weather never wakes the water: its edits do not queue the fluid simulation (`Interact._on_block_change`), so
  freezing and thawing a river - whose generated falls and steps are not at rest under the fluid rules - moves no water.

The game loop does this a few milliseconds per tick (`SYNC_BUDGET`), nearest chunks first; a chunk whose depth
has not changed is skipped, and a chunk is brought up to date at most every 3 s near the player, 7 s within 5
chunks and 15 s farther (each update re-meshes it in the browser). Thresholds are cached per chunk.

A chunk arriving - generated, or read back from disk - is laid with its snow and ice before anyone can see it
(`prepare_chunk`, a `World.prepare` hook: the same sync, `_sync(live=False)`, straight into the chunk on whatever thread
delivers it). `_on_chunk` (a chunk hook on the game thread) then counts it as up to date, unless it came from disk (a
town may still replay building work into it) or water was left open round a swimmer. The live sync goes through
`World.set` with the cause `("weather", None)`.

### Persistence

`weather.json` holds every field of the grid, the snow / wetness / frost fields, the air masses and cyclones, the
timers, the admin override and the state of the weather's random generator, and `restore` puts all of it back
exactly (`tests/test_weather_v2.py`). The snow and ice in the world follow from these fields, so they are not what
keeps a chunk on disk: the weather's edits do not mark a chunk touched (`world.UNTRACKED`), a chunk only the weather
changed is generated afresh when it comes back, and `prepare_chunk` lays its snow, buried plants and ice again exactly
as they were (ice within 0.1 of its threshold - which may or may not have frozen - comes back frozen). A chunk saved for
other reasons keeps them in its file. See persistence.md.

### The browser

**Snow cover.** `Weather.state` sends the snow depth of the 4 x 4 cells round the player (`snowf`); the world shader
(`world.js` `snowDepth`, `snowThreshold`) evaluates the same bilinear depth and the same integer-hash threshold per
column as the server, so the white it paints and the snow blocks agree column for column. It whitens the tops of
the ground, roofs, leaves and bushes, and the top two to four texels of their sides (snow hanging over the edge),
fading in over a few hundredths of a layer instead of popping. Per vertex the mesher writes the biome's snow
factor, lasting snow (snowy lands, and high ground above y 96, 86 in version-1 worlds) and how open to the sky the
vertex is. These are blended across biome borders like the colours, except that a column whose own biome takes no
snow gets none at all: the white never reaches into a desert, where the server lays no snow either.

**Where the sky reaches.** The mesher computes, per column of its padded window, the height above the highest block
that keeps rain and snow off (solid blocks except thin layers, liquids, leaves). A top face is as open as the four
columns round each corner; a side face goes by its own column. Snow cover and wet ground only appear where it is
open, so floors under a roof of stairs, slabs or glass stay dry and bare (sky light leaks through those).
Rain and snow particles stop at `world.rainHeight` (the same idea per column) and never fall into a building.

**Biome colours.** Chunks carry the biome of every column in the `BIOM` trailer (`chunk.py` `to_client`; version-1
chunks get it from the world map). A biome names the average colour its grass and leaves take (`biomes.js`); the
mesher turns that into a multiplier for the half-desaturated texture (so plains keep the painted look and a savanna
really turns olive and yellow, with the painted detail kept), blends it over an 8 x 8 box of columns (a summed-area
table per job) so colours fade across borders, and writes per vertex: the tint (grass, foliage or water by the
face's flag, 1.0 = 128) and the seasonal response (needles and palms keep their colour). The shader moves the colour
from its summer look by the seasonal multipliers (`SEASON_GRASS` / `SEASON_LEAF` in `env.js`) as far as that
response says, keeps the meadow dry / lush patches, and tints only the green fringe of grass block sides (flag 8).
Leaves with their own colour (maple, golden, autumn, blossom) sway too (flag 9); plants with their own colour (dead
bushes, mushrooms, reeds) sway untinted (flag 10). With "Biome colours" off the old single green comes back.

Vertex layout: `aTint` rgb = tint or flower colour, w = flag; `aLight` = sky, block, `ao | exposure << 2`,
snow byte (snow factor x 16 in 5 bits, lasting snow in 2, lasting snow up high in 1); `aNor` w = seasonal
response 0..100.

**Sky and light (`env.js`).** A zenith-to-horizon gradient, a warm golden-hour band low on the sky strongest toward
the sun with a rosy belt opposite, the sun's broad glow and tight halo, a moon halo, twinkling stars of several
sizes and tints. Direct sun is golden and strong just above the horizon; haze in the chunk shader thickens gently
with distance (`uHaze`, more in fog, rain and snow), is warmer toward a low sun (`uFogSun`), and the edge of the
loaded world fades out completely (`uFogNear` / `uFogFar`).

**Clouds (`clouds.js`).** A field of 64 x 64 cells of 10 blocks round the camera drifting with the wind. Each cell
has a base slab and two narrower boxes stacked on it, sized on the GPU from the cell's density (`cloudfield.js`) in
whole blocks, so every cloud has a body and heaps up toward its middle; clouds float at somewhat different heights in
fair weather. Coverage, thickness, height, darkness and the size of the masses follow the weather (heaps when fair, a
grey deck when overcast, a low soft ceiling in rain and snow, thick dark low cloud in a storm). Tops are lit, sides
darken a little downward, undersides are in soft shade, sides and undersides catch warm light from a low sun,
lightning flashes inside them (bolts now and then, sheet flashes more often), and toward the edge of the field they
thin out and melt into exactly the sky behind them (`skyshade.js`, shared with the sky dome), so nothing pops. A
high layer of small pale patches gives fair skies depth. The CPU only sets uniforms.

**Cloud shadows.** The chunk vertex shader follows the sun from each vertex up to the cloud base and reads the same
cloud field (smoothed between cells); the direct sun is dimmed under clouds, so their shadows drift over the land.

**Sun shadows (`shadows.js`, off by default).** The opaque and cut-out chunk meshes (stand-ins sharing their geometry)
are drawn into a 2048 x 2048 depth map from the sun over 176 x 176 blocks round the player, every 0.3 s or when the
player has moved 8 blocks or the sun has turned; the light camera moves in whole texels so shadows don't shimmer.
The world shader (`sunShadow`) offsets the point along its normal against acne, filters 3 x 3 and fades out toward the
map's edge. Leaves cast dappled shadows through the holes in their texture.

**Ambient particles (`particles.js`).** The mesher lists what in a chunk gives off something (`emitters.js`): coffee
cups (a thread of steam), stoves and cooking stations (steam), chimney pots (smoke, more when it is cold and in the
evening), campfires (smoke and embers), braziers (embers), maple / golden / autumn leaves (falling leaves all year),
blossom (petals, more in spring), other broadleaf trees (falling leaves in autumn). Leaves only fall from blocks
over open air. Fireflies rise round the camera on warm, dry nights over the grass and still water of meadows and
swamps (fewer over plains, rivers and forest edges; never over roofs or paving). Two pools of instanced
camera-facing sprites (soft ones blended, glowing ones added) are moved on the CPU without allocating (about 0.2 ms a
frame with both pools full); soft ones take the light where they started (steam in a lit café at night is lit by its
lamps), and steam and smoke also take on the colour of the air they drift in (warm grey at sunset, dark at night).

**Glow (`glow.js`).** Additive halos round the nearest lamps (lanterns, hanging and paper lanterns, rune lamps, neon,
LED panels, lamps, torches, campfires, braziers), pulled toward the camera so the lamp's own faces don't cut them,
flickering for flames; strong at dusk and night, and indoors (low sky light) by day as well. They fade into the haze
and fog with distance like the world does, and spread wider in fog and mist.

## Settings (Settings > Graphics)

| Key | Default | Effect |
|---|---|---|
| `clouds` | on | the blocky clouds |
| `cloud_shadows` | on | cloud shadows on the land |
| `weather_particles` | on | rain and snow (and needed for ambient particles) |
| `ambient_particles` | on | leaves, petals, steam, smoke, embers, fireflies |
| `glow` | on | lamp halos |
| `biome_colors` | on | biome tints (off: one green everywhere) |
| `ground_fx` | on | snow cover and wet ground in the shader |
| `fog` | on | haze and weather fog (off: only the edge of the loaded world fades) |
| `sun_shadows` | off | blocks cast shadows in the sun (a depth map drawn from the sun) |

## How to extend it

* **A new biome:** append it to `BIOMES` in `worldmap.py`, add its look to `biomes.js` (same order) and its snow
  factor to `SNOW_LOOK` in `weather.py`.
* **A block that steams, smokes or falls:** give it a kind in `mesher_worker.js` `buildTables` (`named`), and if it
  is a new kind add it to `emitters.js` and handle it in `particles.js` (`_spawn`, `_emit`, `_step`, `_write`).
  Anything with light 9 or more glows; tune its halo in `glow.js` (`look`).
* **Something new on the ground:** keep it a cell field in `Weather` (update it in `_ground`, save it in
  `to_json` / `from_json`) and send what the browser needs in `state`.

## Pitfalls

* The snow threshold exists twice (Python and GLSL) and must stay identical: same hash constants, same lattice,
  same order of operations (`snow_threshold` in `weather.py`, `snowThreshold` in `world.js`).
* Snow layers are solid, but they do not count as cover for the sky test (`COVERS` in the mesher) - otherwise the
  ground next to a snowy column would look sheltered.
* Every change the weather makes must go through `put` in `_sync` (both modes) with the cause `("weather", None)`: a
  change with another cause makes the chunk touched (saved for good), and one made straight into a loaded chunk is
  never seen by the browser. `prepare_chunk` runs off the game thread: it may change only the chunk it is given, and
  reads the game's lists only by copying them in one go (`_bodies`); the threshold cache it fills is pruned by walking
  a list of the loaded chunks, never the cache itself.
* Only the weather's edits are untracked: the fluid simulation, growing plants, builders and people make a chunk
  touched, as they must (nothing else recomputes what they did).
* Snow appearing or melting re-meshes only its own chunk (`World.set` skips the neighbours for thin layers);
  anything that changes neighbours' faces or light must still mark them.
* Keep `env_at` cheap: people call it every tick. It reads the four values it needs through `_env_sample` (temp, speed,
  kind, storm, computed exactly as `sample` computes them), not the whole `sample`: a field `env_at` starts using must be
  added there the same way (tests/test_lag.py checks the two agree).
* Snow is laid and melted in many blocks at once, sometimes just while the browser streams chunks in (a chunk arrives
  with its snow, but the depth may move on while it is on its way). Chunk data comes over HTTP and block edits over the
  socket, so an edit can overtake the data it belongs to: `World.set` keeps edits for chunks still loading
  (`pendingEdits`) and `_ingest` replays them in order. Without that, a chunk can keep showing snow that has long
  melted (or miss snow that fell).
