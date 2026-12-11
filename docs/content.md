# Adding content: blocks, items, recipes, clothing, stations, buildings

All registries are plain Python tables loaded at import time. The browser gets them from `/api/registry`
(`App.registry`), so a server restart picks up new content; nothing in `web/` needs a list of keys.

## Blocks - `sentient/world/blocks.py`

```python
_add("marble_bench", "Marble Bench", shape="slab", tex={"all": "marble"}, hardness=4, tool="pickaxe",
     mat="stone", color=(220, 220, 215), furniture="seat", tags=["decor"])
```

* `shape` decides collision and meshing (`cube`, `slab`, `stairs`, `door`, `fence`, `pane`, `table`, `chair`,
  `bed`, `cross`, ...). A new shape needs work in three places - see navigation.md.
* `furniture` makes builders and NPCs treat it as something to use (`seat`, `bed`, `storage`, `table`,
  `water_source`, `toilet`, `bath`, `sink`, `keg`, `hearth`...).
* Block ids are assigned in order; **append new blocks at the end** of their section so ids of existing saved
  blocks never shift.
* Profession stations are listed in `STATION_DEFS` (key, label, profession, store type, colour, motif). A
  building with a door and a station becomes that kind of store (`sim/towns.py`, tested by
  `tests/test_stores.py`).

The **NPC Display Stand** (`display_stand`, appended after `STATION_DEFS` and before `NUM_BLOCKS` so no id moves; never
generated in any world) is the one block of shape `plate`: a 3/16 slab whose collision box is the same on the server
(`blocks.collision_boxes`) and in the browser (`shapes.js` `computeBoxes`, checked by `tests/test_collision.py`). Not
opaque (neighbours are not culled against it, sight passes over it), `light` 6 (a soft glow, below the halo threshold),
`pass` opaque (walkable, though an occupied field's column is impassable to path planning). Textures `display_top`,
`display_side` (also the bottom) and `display_emit` on the `front` slot (`textures.js`); its icon uses the side. Its item
`b:display_stand` (stack 1, value 20, weight 6) drops when it is broken, with any tool. It carries a tile (below) and its
behaviour is `sim/display.py`; settings are the pure `sim/display_cfg.py` table (`SPEC`) shared with `web/js/display_pose.js`
- a new setting goes into both, with the same range, default and number of decimals (`tests/test_display_stand.py` checks
they clean every input identically).

## Items - `sentient/items/items.py`

```python
food("honey_cake", "Honey Cake", 7, value=3, sprite=spr("bread", "#e0b050", "#a07020"), tags=["baked"])
item("smartphone", "Pocket Telephone", "goods", stack=1, value=200, sprite=spr("phone", "#202028", "#4080f0"))
```

Food carries `nutrition` (and `hydration`, `alcohol`, `poison`); people only eat things that are not raw and
have `nutrition >= 1` (`npcs.is_meal`) and drink things with `hydration > 3` (`npcs.is_drink`). Weapons carry
`weapon: {dmg, type, skill, reach, speed}`. Keys are saved in inventories - never rename a key, add a new one.

An item that does something when used on a person needs a client hook (`player.js`: right-click on an entity
with it in hand) and a server message - the NPC Collar (`npc_collar`, sprite kind `collar` in `sprites.js`)
sends `{t: 'collar', id}` and `{t: 'collar_tug'}`; the player starts with it in hotbar slot 8
(`Player.give_collar`, also given once to older saves via `kit`). The NPC Display Stand comes the same way: a new world's
starter kit has one in the pack, and an older save gets one once (`kit` 3 -> 4, `Player.give_display_stand`, with a notice
on joining; a full pack gets none and is tried again next load).

## Recipes - `sentient/items/crafting.py`

```python
R("honey_cake", "honey_cake", {"flour": 2, "honey": 1}, station="bakery_oven", tier=1, time=6.0, skill="cooking")
```

`station=None` means hand crafting (2x2 grid, at most 4 input stacks). Station upgrades are in `UPGRADES`.

## Clothing - `sentient/items/clothing.py`

```python
"rain_poncho": G("Rain Poncho", "jacket", "u", ["practical", "outdoorsy"], ("farmer", "fisher"),
                 cultures=("hearth", "meridian"), cover=("chest", "abdomen", "back", "upper_arms"), warmth=0.35,
                 shape={"kind": "cloak"}, pal="bright"),
```

* `slot`: `inner_top`, `inner_bottom`, `outer_top`, `outer_bottom`, `feet_inner`, `feet_outer`, `hat`, `face`,
  `jacket`. `gender`: `"m"`, `"f"` or `"u"`.
* `tags` are matched against the wearer's persona tags; `occ` lists professions that wear it for work;
  `cultures`, `wealth` (tiers 0-4), `warmth` (about 1 for a full summer outfit, 1.8 for winter wear),
  `formality`, `cover` (body regions it covers - modesty and the touch system use this).
* `shape` must be a kind the browser can paint (`web/js/skin.js`): tops `shirt`, `tee`, `tank`, `sweater`,
  `dress`, `robe`, `tunic`, `vest`, `mail`, `corset`, `wrap`, `harness`; bottoms `pants`, `skirt`, `overalls`;
  jackets `jacket`, `coat`, `cloak`, `apron`, `tabard`; feet `shoes`, `boots`, `sandals`, `socks`; hats
  `hat` with a `style`; face `glasses`, `goggles`, `monocle`, `eyepatch`, `scarf`. Options such as
  `sleeve`, `neck`, `length`, `fit`, `mat: "leather" | "metal"`, `buttons`, `hood`, `apron` are read by the
  painter; unknown options are ignored. Generation 2 added `sleeve: "wide"` (hanging kimono sleeves), `neck:
  "cross" | "sailor" | "stand"`, `obi: "bow" | "taiko" | "band"`, `lower: "hakama"` with `lower_col`, `trim: "gold"
  | "teal" | "silver" | "neon"`, `sash`, `stole`, `rune`, `clasp`, `crest`, `ties`, `badge`; trousers `cargo`,
  `gathered`, `wraps`; skirts `hakama`; socks and boots `tabi`; sandals `style: "geta" | "zori"`; shoes `chunky`;
  jackets `style: "bomber" | "puffer" | "patrol"`, `quilted`, `collar_band`, `crest: "back"`, `emblem`, `pockets`,
  `sleeveless`, `sleeve: "wide"`; aprons `waist`; tabards `layered`, `emblem: "rune"`; cloaks `hood`; the kind
  `sash`; face `mask` and glasses `tint`; hats `bucket`, `eboshi`, `headband`, `kanzashi`, `peaked`, `diadem` and
  `gem` / `crest` on circlets and helmets; patterns `scale`, `quilt`, `sashiko`.
* `ctx="sleep"` (or `"beach"`) keeps a garment out of everyday outfits; nightwear comes from `nightwear_set`.
* Outfit rules (used by the generation-2 peoples' clothes): `kit` groups garments that go together (+1 per garment
  of the same kit already chosen, -1.5 per garment of another kit); `needs="wafuku"` allows a garment only over a
  garment of that kit (tabi, geta, zori, hakama); `sole=True` makes the rest of the outfit's socks, shoes, hat and
  jacket come from the garment's own kit (a kimono takes zori and a haori, never sneakers); `uniform=True` keeps a
  trade's garment (shrine vestments, a warden's scale coat) to that trade at work; `season="summer"` prefers it in
  that season (a yukata).
* Dress codes per people: `CULTURE_DRESS` in `clothing.py`. A people with `own` keeps to its own dress both ways
  (nobody else wears what is made only for them; they never wear another people's); `avoid` lists shared garments
  they still never wear, `basics` (the Elder Remnant) the only shared ones they do; `face`, `hat`, `jacket`,
  `work_hats` and `work_jackets` add drive to wear those layers. Older peoples have no entry and are unchanged.
  `tests/test_culture_clothing.py` keeps a fingerprint of the older peoples' outfits (re-record it with `record`
  only when their clothes change on purpose) and checks every profession gets complete work clothes.
* Modesty (`modesty_state`) weighs what a public place expects covered; a region covered only by underwear
  (an inner bottom, or a chest-only inner top such as a bra or wrap) counts as mostly bare
  (`UNDERWEAR_BARE`). Inner tops that cover chest, belly and back (undershirts, camisoles) count as dressed.
* Age rules: anything grown-up goes in `ADULT_ONLY`; children only get the inner tops in `CHILD_INNER_TOPS`;
  school clothes (`YOUTH_ONLY`) stop at 22 and a baby's things (`BABY_ONLY`) at `BABY_AGE`. `age_ok` holds them for
  every generated outfit, and `wearable(inst, sex, age)` (their sex and age) for every other way a garment reaches
  someone: the shop, a loan, something found or carried. Keep everything non-explicit.
* Newborns: `newborn_outfit` dresses a baby in a little top, something over the legs and an under layer of their
  people (`NEWBORN`, `NEWBORN_OTHERS` for the older peoples) - decent by `modesty_state`; `grown_wardrobe` gives them
  a child's wardrobe of their people at `BABY_AGE`. A garment made only for babies gets `ctx="baby"` (out of every
  other outfit, shop and wardrobe) and a place in `BABY_ONLY`.
* `layer_fits(outfit, g)` says whether a garment may go on over an outfit by the kit rules above (the winter layer
  uses it). `in_nightwear(outfit)` tells nightwear (`ctx="sleep"`) apart.
* Check the result with a gallery render (testing.md) - garments are painted onto the 64x64-style skin plus
  3D pieces (skirts, hoods, brims, capes, hanging sleeves, obi knots): `node tools/outfit_shots.mjs --outfits
  set.json` renders chosen outfits, `--culture neo --kind work --prof barista` generated people.

## Buildings - `sentient/build/`

`city_engine.py` plans towns and plots; `house_engine.py` and `mega.py` fill them with `Blueprint` blocks.
Builders place **anchors** that NPCs use: `bp.anchor("bed", x, y, z, face=f, foot=..., stand=(...))`,
`"seat"`, `"storage"`, `"pantry"`, `"station"`, `"counter"`, `"water_source"`, `"hearth"`, `"door"` (with
`o`/`i`, the cells just outside and inside) and more. Always give a `stand` cell a person fits in, beside the
block (the walkability test checks this).

After changing a builder run `tests/test_buildings.py` (every plot of every town is built and walked) and
`tests/test_stores.py`.
