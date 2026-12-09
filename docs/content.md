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
(`Player.give_collar`, also given once to older saves via `kit`).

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
  painter; unknown options are ignored.
* `ctx="sleep"` (or `"beach"`) keeps a garment out of everyday outfits; nightwear comes from `nightwear_set`.
* Modesty (`modesty_state`) weighs what a public place expects covered; a region covered only by underwear
  (an inner bottom, or a chest-only inner top such as a bra or wrap) counts as mostly bare
  (`UNDERWEAR_BARE`). Inner tops that cover chest, belly and back (undershirts, camisoles) count as dressed.
* Age rules: anything grown-up goes in `ADULT_ONLY`; children only get the inner tops in `CHILD_INNER_TOPS`.
  Keep everything non-explicit.
* Check the result with a gallery render (testing.md) - garments are painted onto the 64x64-style skin plus
  3D pieces (skirts, hoods, brims, capes).

## Buildings - `sentient/build/`

`city_engine.py` plans towns and plots; `house_engine.py` and `mega.py` fill them with `Blueprint` blocks.
Builders place **anchors** that NPCs use: `bp.anchor("bed", x, y, z, face=f, foot=..., stand=(...))`,
`"seat"`, `"storage"`, `"pantry"`, `"station"`, `"counter"`, `"water_source"`, `"hearth"`, `"door"` (with
`o`/`i`, the cells just outside and inside) and more. Always give a `stand` cell a person fits in, beside the
block (the walkability test checks this).

After changing a builder run `tests/test_buildings.py` (every plot of every town is built and walked) and
`tests/test_stores.py`.
