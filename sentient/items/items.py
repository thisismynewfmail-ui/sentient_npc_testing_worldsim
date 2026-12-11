"""SMART item engine: the item registry.

Every item definition carries gameplay data (category, stack size, base value,
weight, tags, tool/weapon/food/potion/seed/clothing data) and a sprite spec
{"t": template, "c": [palette colours], "o": overlay} that the browser turns
into a 16x16 pixel-art icon procedurally (web/js/itemsprites.js).

Item *instances* are small dicts: {"k": key, "n": count, "q": quality,
"d": durability, ...} with optional genome ("g"), colour ("col"), custom name,
text, owner, favourite flag, etc.  Clothing instances are generated per
person (see clothing.py) and carry their own appearance data.
"""
from ..world import blocks as B

ITEMS = {}
ORDER = []


def item(key, name, cat, **kw):
    d = {"key": key, "name": name, "cat": cat, "stack": 64, "value": 1.0, "weight": 0.2, "tags": [],
         "sprite": {"t": "lump", "c": ["#888888"]}}
    d.update(kw)
    if key in ITEMS:
        ITEMS[key].update(d)
    else:
        ORDER.append(key)
        ITEMS[key] = d
    return d


def spr(t, *colors, o=None):
    s = {"t": t, "c": list(colors)}
    if o:
        s["o"] = o
    return s


# ---------------------------------------------------------------------------
# block items (anything placeable)
_NO_ITEM = {"air", "water", "lava", "bedrock", "farmland", "path", "snow_layer", "crop_wheat", "crop_carrot", "crop_potato",
            "crop_flax", "crop_cabbage", "crop_grape", "crop_hops", "crop_cotton", "crop_barley", "crop_tomato", "crop_coffee",
            "crop_tobacco", "windmill_sail", "waterwheel"}
for _b in B.BLOCKS:
    if _b["name"] in _NO_ITEM:
        continue
    col = "#%02x%02x%02x" % tuple(_b["color"])
    item("b:" + _b["name"], _b["label"], "block", block=_b["id"], value=max(0.5, _b["value"] * 1.0 + _b["hardness"] * 0.3),
         weight=1.0 if _b["solid"] else 0.2, tags=list(_b["tags"]) + ["block"], sprite={"t": "block", "b": _b["id"], "c": [col]})
# stations are valuable
for _k, _label, _prof, _store, _col, _motif in B.STATION_DEFS:
    ITEMS["b:" + _k]["value"] = 60.0
    ITEMS["b:" + _k]["tags"] = ITEMS["b:" + _k]["tags"] + ["station", _prof]
# the NPC Display Stand (sim/display.py): one to a stack, heavy alloy, a modest price at any pawnshop
_ds = ITEMS["b:display_stand"]
_ds.update({"stack": 1, "value": 20.0, "weight": 6.0})
_ds["tags"] = _ds["tags"] + [t for t in ("restraint", "alien") if t not in _ds["tags"]]

# ---------------------------------------------------------------------------
# raw materials
item("stick", "Stick", "material", value=0.2, sprite=spr("stick", "#7a5a32", "#5a4020"), tags=["wood", "fuel", "throwable"])
item("rock", "Rock", "material", value=0.1, weight=0.5, sprite=spr("rock", "#8a8a8a", "#6a6a6a"), tags=["stone", "throwable"])
item("pebble", "Smooth Pebble", "material", value=0.3, sprite=spr("pebble", "#b0aaa0", "#8a847a"), tags=["stone", "trinket"])
item("flint", "Flint", "material", value=0.5, sprite=spr("shard", "#3a3a40", "#5a5a64"), tags=["stone"])
item("clay_ball", "Clay", "material", value=0.4, sprite=spr("lump", "#a4a8b8", "#8a8ea0"), tags=["clay"])
item("brick", "Brick", "material", value=0.8, sprite=spr("ingot", "#a8573e", "#7a3a28"), tags=["masonry"])
item("charcoal", "Charcoal", "material", value=0.6, sprite=spr("lump", "#2a2a2a", "#444"), tags=["fuel"])
item("coal", "Coal", "material", value=0.8, sprite=spr("lump", "#1e1e22", "#3a3a40"), tags=["fuel", "ore"])
item("ash_pile", "Ash", "material", value=0.1, sprite=spr("dust", "#9a9a9a"), tags=["lye"])
item("sand_pile", "Sand", "material", value=0.1, sprite=spr("dust", "#e0d4a0"), tags=["glass"])
item("lime", "Quicklime", "material", value=1.0, sprite=spr("dust", "#f0f0e8"), tags=["plaster"])
item("plaster_mix", "Plaster", "material", value=1.5, sprite=spr("dust", "#ece6d6", "#c8c0b0"), tags=["building"])
item("mortar", "Mortar", "material", value=1.2, sprite=spr("dust", "#b8b0a0"), tags=["building"])
item("nails", "Nails", "material", value=0.5, sprite=spr("nails", "#9a9aa4"), tags=["metal", "building"])
item("rope", "Rope", "material", value=1.0, sprite=spr("rope", "#b89a60", "#8a7040"), tags=["fiber"])
item("thread", "Thread", "material", value=0.4, sprite=spr("spool", "#e8e0d0", "#a08050"), tags=["fiber", "textile"])
item("wool", "Wool", "material", value=1.0, sprite=spr("ball", "#f0f0ea", "#d0d0c8"), tags=["fiber", "textile"])
item("flax_fiber", "Flax Fiber", "material", value=0.6, sprite=spr("fiber", "#d8c890"), tags=["fiber"])
item("cotton_boll", "Cotton", "material", value=0.7, sprite=spr("ball", "#fafafa", "#e0e0e0"), tags=["fiber"])
for _c, _hex in (("linen", "#e8dcc0"), ("cotton", "#f4f4f0"), ("wool", "#d8d0c0"), ("silk", "#f0e0f0"), ("denim", "#3a5a8a"),
                 ("canvas", "#c8b890"), ("velvet", "#6a1a3a"), ("synthetic", "#c0d0e0")):
    item("cloth_" + _c, _c.capitalize() + " Cloth", "material", value={"silk": 8, "velvet": 6, "synthetic": 2.5}.get(_c, 2.0),
         sprite=spr("bolt", _hex, "#6a5a40"), tags=["textile", "cloth"])
item("hide", "Raw Hide", "material", value=1.5, sprite=spr("hide", "#9a6a40", "#7a5030"), tags=["leather"])
item("leather", "Leather", "material", value=3.0, sprite=spr("hide", "#7a4a28", "#5a3418"), tags=["leather"])
item("fur", "Fur Pelt", "material", value=4.0, sprite=spr("hide", "#6a5a4a", "#4a3a2a"), tags=["leather", "warm"])
item("feather", "Feather", "material", value=0.3, sprite=spr("feather", "#f0f0f0", "#a0a0a0"), tags=["fletching", "writing"])
item("bone", "Bone", "material", value=0.3, sprite=spr("bone", "#ece6d6", "#c8c0b0"), tags=["bone"])
item("honeycomb", "Honeycomb", "material", value=2.0, sprite=spr("comb", "#f0b030", "#c08010"), tags=["apiary"])
item("beeswax", "Beeswax", "material", value=2.5, sprite=spr("bar", "#f0d070", "#c0a040"), tags=["wax"])
item("tallow", "Tallow", "material", value=1.0, sprite=spr("bar", "#f0ead0", "#d0c8a8"), tags=["wax", "fat"])
item("lye", "Lye", "material", value=1.0, sprite=spr("jar", "#d0d8e0", "#8a9aa8"), tags=["soap"])
item("soap", "Soap Bar", "goods", value=3.0, sprite=spr("bar", "#e8f0f0", "#b0c8c8"), tags=["hygiene", "chandlery"])
item("candle", "Candle", "goods", value=1.5, sprite=spr("candle", "#f0e8d0", "#f0a030"), tags=["light", "chandlery"],
     block=B.bid("candle"))
item("paper", "Paper", "material", value=1.0, sprite=spr("sheet", "#f4f0e4", "#c8c0b0"), tags=["writing"])
item("parchment", "Parchment", "material", value=2.0, sprite=spr("sheet", "#e8d8b0", "#b8a070"), tags=["writing"])
item("pulp", "Paper Pulp", "material", value=0.4, sprite=spr("lump", "#e0dccf"), tags=["writing"])
item("ink", "Ink", "material", value=1.5, sprite=spr("vial", "#141420", "#404060"), tags=["writing"])
item("quill", "Quill", "tool", stack=1, value=1.0, sprite=spr("feather", "#f0f0f0", "#202020"), tags=["writing"])
item("book_blank", "Blank Book", "goods", value=6.0, sprite=spr("book", "#7a4a28", "#e8e0c8"), tags=["book"])
item("book", "Book", "book", stack=1, value=10.0, sprite=spr("book", "#5a2a20", "#e8e0c8"), tags=["book", "knowledge"])
item("note", "Note", "book", stack=1, value=0.2, sprite=spr("sheet", "#f4f0e4", "#404040"), tags=["text"])
item("letter", "Letter", "book", stack=1, value=0.2, sprite=spr("letter", "#f4f0e4", "#a02020"), tags=["text"])
item("map_scroll", "Map", "book", stack=1, value=8.0, sprite=spr("scroll", "#e8d8b0", "#6a8a4a"), tags=["map"])
item("newspaper", "Newspaper", "book", stack=1, value=0.5, sprite=spr("sheet", "#e0dcd0", "#303030"), tags=["text", "news"])
item("glass_bottle", "Glass Bottle", "goods", value=1.0, sprite=spr("bottle", "#c0e0f0", "#80a0b0"), tags=["glass", "container"])
item("goblet", "Fine Goblet", "goods", stack=16, value=12.0, sprite=spr("goblet", "#e0c050", "#a08020"), tags=["luxury", "glass"])
item("glass_goblet", "Glass Goblet", "goods", stack=16, value=5.0, sprite=spr("goblet", "#c8e4f0", "#8ab0c0"), tags=["glass"])
item("clay_pot", "Clay Pot", "goods", stack=16, value=2.0, sprite=spr("pot", "#b06040", "#804028"), tags=["pottery", "container"])
item("jug", "Jug", "goods", stack=16, value=3.0, sprite=spr("jug", "#c08050", "#905830"), tags=["pottery", "container"])
item("plate", "Glazed Plate", "goods", stack=16, value=2.5, sprite=spr("plate", "#f0f0f0", "#4060a0"), tags=["pottery"])
item("bucket", "Bucket", "tool", stack=16, value=3.0, sprite=spr("bucket", "#9aa0a8", "#60666e"), tags=["container"])
item("bucket_water", "Water Bucket", "tool", stack=1, value=3.0, sprite=spr("bucket", "#9aa0a8", "#3060c0"), tags=["container", "water"])
item("bucket_milk", "Milk Bucket", "food", stack=1, value=4.0, sprite=spr("bucket", "#9aa0a8", "#f8f8f8"), tags=["milk"],
     food={"nutrition": 6, "hydration": 18})
for _dye, _hex in (("red", "#b02020"), ("orange", "#e07020"), ("yellow", "#e0c020"), ("green", "#40902a"), ("blue", "#2a4ab0"),
                   ("purple", "#7a2ab0"), ("pink", "#e070a0"), ("black", "#1a1a1a"), ("white", "#f0f0f0"), ("brown", "#6a4020"),
                   ("cyan", "#20a0a0"), ("gray", "#808080")):
    item("dye_" + _dye, _dye.capitalize() + " Dye", "material", value=2.0, sprite=spr("vial", _hex, "#404040"),
         tags=["dye", _dye], color=_hex)
# ores, ingots, gems
for _k, _n, _c1, _c2, _v in (("iron", "Iron", "#c8b4a0", "#8a7060", 2.0), ("copper", "Copper", "#e08050", "#a05030", 1.5),
                             ("tin", "Tin", "#d0d4d8", "#9098a0", 1.5), ("gold", "Gold", "#f0d040", "#b09020", 8.0),
                             ("silver", "Silver", "#e8ecf0", "#a8b0b8", 5.0)):
    item("raw_" + _k, "Raw " + _n, "ore", value=_v, sprite=spr("ore", _c1, "#6a6a6a"), tags=["ore", _k])
    item(_k + "_ingot", _n + " Ingot", "material", value=_v * 2.5, weight=0.6, sprite=spr("ingot", _c1, _c2), tags=["metal", _k])
    item(_k + "_nugget", _n + " Nugget", "material", value=_v * 0.25, sprite=spr("nugget", _c1, _c2), tags=["metal", _k])
item("bronze_ingot", "Bronze Ingot", "material", value=5.0, weight=0.6, sprite=spr("ingot", "#c08a40", "#8a5a20"), tags=["metal", "bronze"])
item("brass_ingot", "Brass Ingot", "material", value=6.0, weight=0.6, sprite=spr("ingot", "#e0b850", "#a07a20"), tags=["metal", "brass"])
item("steel_ingot", "Steel Ingot", "material", value=10.0, weight=0.6, sprite=spr("ingot", "#a8b0bc", "#606874"), tags=["metal", "steel"])
item("scrap_metal", "Scrap Metal", "material", value=0.8, sprite=spr("scrap", "#8a6a50", "#5a5a5a"), tags=["metal", "scrap"])
item("saltpeter", "Saltpeter", "material", value=2.0, sprite=spr("dust", "#f0f0f0", "#c0c0c0"), tags=["ore", "gunpowder"])
item("sulfur", "Sulfur", "material", value=2.0, sprite=spr("dust", "#e0e040", "#a0a020"), tags=["ore", "gunpowder"])
item("gunpowder", "Gunpowder", "material", value=4.0, sprite=spr("dust", "#3a3a3a", "#202020"), tags=["gunpowder", "explosive"])
item("salt", "Salt", "food", value=0.8, sprite=spr("dust", "#fafafa", "#d8d8d8"), tags=["spice", "preserve"])
for _g, _n, _hex, _v in (("ruby", "Ruby", "#d01838", 40), ("sapphire", "Sapphire", "#1838d0", 40), ("emerald", "Emerald", "#18b048", 45),
                         ("amethyst", "Amethyst", "#9a40d0", 25), ("topaz", "Topaz", "#f0a020", 25), ("diamond", "Diamond", "#a0f0f0", 90),
                         ("quartz", "Quartz", "#f0f0f0", 8)):
    item("gem_" + _g, _n, "gem", value=_v, sprite=spr("gem", _hex, "#ffffff"), tags=["gem", "luxury", _g])
item("gear", "Gear", "material", value=4.0, sprite=spr("gear", "#a8a8b0", "#6a6a74"), tags=["mechanical"])
item("spring", "Spring", "material", value=3.0, sprite=spr("spring", "#c0c0c8"), tags=["mechanical"])
item("pipe_section", "Pipe Section", "material", value=3.0, sprite=spr("pipe", "#9a8a70"), tags=["mechanical"])
item("wire", "Copper Wire", "material", value=2.5, sprite=spr("coil", "#e08050"), tags=["electrical"])
item("lens", "Glass Lens", "material", value=6.0, sprite=spr("lens", "#c0e8f8", "#6090a0"), tags=["optics"])
item("clockwork", "Clockwork Mechanism", "material", value=25.0, sprite=spr("gear", "#e0b850", "#8a6a20"), tags=["mechanical", "luxury"])

# ---------------------------------------------------------------------------
# tools (material tier 0..5)
TOOL_MATS = [("wood", "Wooden", "#9a7a48", 0, 40, 0.6), ("stone", "Stone", "#8a8a8a", 1, 90, 0.8),
             ("copper", "Copper", "#e08050", 1, 140, 1.0), ("bronze", "Bronze", "#c08a40", 2, 220, 1.15),
             ("iron", "Iron", "#c8c8cc", 3, 320, 1.3), ("steel", "Steel", "#a8b0bc", 4, 520, 1.55)]
TOOL_KINDS = [("pickaxe", "Pickaxe", "pickaxe"), ("axe", "Axe", "axe"), ("shovel", "Shovel", "shovel"), ("hoe", "Hoe", "hoe"),
              ("knife", "Knife", "knife"), ("hammer", "Hammer", "hammer"), ("saw", "Saw", "saw"), ("sickle", "Sickle", "sickle"),
              ("shears", "Shears", "shears")]
for _m, _mn, _col, _tier, _dur, _spd in TOOL_MATS:
    for _k, _kn, _tool in TOOL_KINDS:
        if _m == "wood" and _k in ("knife", "shears", "saw", "sickle"):
            continue
        dmg = {"axe": 4, "pickaxe": 3, "knife": 3, "hammer": 3, "sickle": 3}.get(_k, 2) + _tier
        item("%s_%s" % (_m, _k), "%s %s" % (_mn, _kn), "tool", stack=1, value=(2 + _tier * 4) * (1.5 if _k == "pickaxe" else 1.0),
             weight=1.2, sprite=spr(_k, _col, "#6a4a28"), tags=["tool", _tool, _m],
             tool={"kind": _tool, "tier": _tier, "speed": _spd, "dur": _dur},
             weapon={"dmg": dmg, "type": "cut" if _k in ("axe", "knife", "sickle", "shears", "saw") else "blunt", "speed": 1.0,
                     "skill": "knife" if _k == "knife" else "melee", "reach": 2.6})
item("fishing_rod", "Fishing Rod", "tool", stack=1, value=4.0, sprite=spr("rod", "#9a7a48", "#e0e0e0"), tags=["tool", "fishing"],
     tool={"kind": "fishing", "tier": 1, "speed": 1.0, "dur": 120})
item("lockpick", "Lockpick", "tool", stack=8, value=6.0, sprite=spr("pick", "#a0a0a8"), tags=["tool", "crime", "sketchy"])
# a steel collar on a length of chain: use it on a grown-up to collar them and lead them on the chain; use it on them
# again to take it off (see NPCManager.collar_toggle)
item("npc_collar", "NPC Collar", "tool", stack=1, value=12.0, weight=1.4, sprite=spr("collar", "#a4a9b2", "#5c616a"),
     tags=["tool", "restraint", "metal"])
item("lantern_item", "Hand Lantern", "tool", stack=1, value=6.0, sprite=spr("lantern", "#303030", "#f0c040"), tags=["light"],
     block=B.bid("lantern"))
item("torch", "Torch", "tool", value=0.5, sprite=spr("torch", "#7a5a32", "#f0a020"), tags=["light", "fuel"], block=B.bid("torch"))
item("compass", "Compass", "tool", stack=1, value=12.0, sprite=spr("compass", "#c09030", "#e04040"), tags=["navigation"])
item("pocket_watch", "Pocket Watch", "tool", stack=1, value=30.0, sprite=spr("watch", "#e0c050", "#f0f0f0"), tags=["luxury", "time"])
item("spyglass", "Spyglass", "tool", stack=1, value=25.0, sprite=spr("spyglass", "#c09030", "#c0e8f8"), tags=["optics"])
item("house_key", "House Key", "key", stack=1, value=0.0, sprite=spr("key", "#c0a040"), tags=["key"])
item("saddle", "Saddle", "tool", stack=1, value=20.0, sprite=spr("saddle", "#7a4a28", "#c0a040"), tags=["animal"])
item("leash", "Leash", "tool", stack=8, value=3.0, sprite=spr("rope", "#9a7a48"), tags=["animal"])
item("animal_feed", "Animal Feed", "material", value=0.5, sprite=spr("sack", "#c8b070", "#8a6a30"), tags=["animal", "feed"])
item("bait", "Bait", "material", value=0.3, sprite=spr("worm", "#c07070"), tags=["fishing"])

# ---------------------------------------------------------------------------
# weapons
def weapon(key, name, dmg, wtype, skill, value, sprite, reach=2.8, speed=1.0, tags=(), **kw):
    item(key, name, "weapon", stack=1, value=value, weight=kw.pop("weight", 1.5), sprite=sprite, tags=["weapon"] + list(tags),
         weapon=dict({"dmg": dmg, "type": wtype, "skill": skill, "reach": reach, "speed": speed}, **kw.pop("wextra", {})), **kw)


weapon("club", "Club", 4, "blunt", "melee", 2, spr("club", "#7a5a32"), tags=["improvised"])
weapon("shiv", "Shiv", 4, "pierce", "knife", 3, spr("dagger", "#9a9a9a", "#4a4a4a"), reach=2.2, speed=1.4, tags=["sketchy", "concealable"])
weapon("brass_knuckles", "Brass Knuckles", 4, "blunt", "unarmed", 8, spr("knuckles", "#e0b850"), reach=2.0, speed=1.5,
       tags=["sketchy", "concealable"])
weapon("dagger", "Dagger", 5, "pierce", "knife", 10, spr("dagger", "#c8c8cc", "#6a4a28"), reach=2.3, speed=1.4, tags=["concealable"])
weapon("switchblade", "Switchblade", 5, "pierce", "knife", 14, spr("dagger", "#d0d0d8", "#202020"), reach=2.2, speed=1.5,
       tags=["sketchy", "concealable", "modern"])
weapon("short_sword", "Short Sword", 7, "cut", "melee", 25, spr("sword", "#c8c8cc", "#7a5a32"), reach=2.8)
weapon("long_sword", "Longsword", 9, "cut", "melee", 45, spr("sword", "#d8d8e0", "#5a3a20"), reach=3.0, speed=0.85)
weapon("spear", "Spear", 7, "pierce", "melee", 15, spr("spear", "#c8c8cc", "#9a7a48"), reach=3.6, speed=0.9)
weapon("mace", "Mace", 8, "blunt", "melee", 30, spr("mace", "#9a9aa4", "#6a4a28"), reach=2.7, speed=0.8)
weapon("war_axe", "War Axe", 9, "cut", "melee", 35, spr("axe", "#a8b0bc", "#5a3a20"), reach=2.8, speed=0.8)
weapon("sledgehammer", "Sledgehammer", 10, "blunt", "melee", 20, spr("hammer", "#6a6a74", "#9a7a48"), reach=2.8, speed=0.6)
weapon("crowbar", "Crowbar", 6, "blunt", "melee", 8, spr("crowbar", "#a03030"), reach=2.6, speed=1.0, tags=["tool", "sketchy"])
weapon("bow", "Hunting Bow", 6, "pierce", "bow", 18, spr("bow", "#9a7a48", "#e0e0e0"), reach=40, speed=0.7, wextra={"ammo": "arrow"})
weapon("crossbow", "Crossbow", 9, "pierce", "bow", 40, spr("crossbow", "#7a5a32", "#8a8a8a"), reach=50, speed=0.4, wextra={"ammo": "bolt"})
weapon("flintlock_pistol", "Flintlock Pistol", 14, "firearm", "firearm", 60, spr("pistol", "#5a3a20", "#8a8a8a"), reach=30, speed=0.25,
       wextra={"ammo": "lead_shot", "mag": 1, "noise": 1.0}, tags=["firearm"])
weapon("musket", "Musket", 18, "firearm", "firearm", 90, spr("rifle", "#5a3a20", "#8a8a8a"), reach=60, speed=0.15,
       wextra={"ammo": "lead_shot", "mag": 1, "noise": 1.0}, tags=["firearm"], weight=4.0)
weapon("revolver", "Revolver", 16, "firearm", "firearm", 140, spr("revolver", "#3a3a40", "#7a5a32"), reach=40, speed=0.6,
       wextra={"ammo": "cartridge", "mag": 6, "noise": 1.0}, tags=["firearm", "concealable"])
weapon("unmarked_pistol", "Unmarked Pistol", 15, "firearm", "firearm", 110, spr("pistol", "#202020", "#505050"), reach=35, speed=0.7,
       wextra={"ammo": "cartridge", "mag": 8, "noise": 0.9}, tags=["firearm", "sketchy", "concealable", "modern"])
weapon("rifle", "Rifle", 24, "firearm", "firearm", 220, spr("rifle", "#3a2a20", "#5a5a60"), reach=90, speed=0.35,
       wextra={"ammo": "cartridge", "mag": 5, "noise": 1.0}, tags=["firearm"], weight=4.0)
weapon("shotgun", "Shotgun", 28, "firearm", "firearm", 180, spr("shotgun", "#4a3020", "#5a5a60"), reach=20, speed=0.3,
       wextra={"ammo": "shell", "mag": 2, "noise": 1.0, "pellets": 6}, tags=["firearm"], weight=3.6)
for _a, _n, _hex, _v in (("arrow", "Arrow", "#9a7a48", 0.5), ("bolt", "Crossbow Bolt", "#6a6a6a", 0.8), ("lead_shot", "Lead Shot", "#5a5a64", 0.6),
                         ("cartridge", "Cartridge", "#d0a040", 1.2), ("shell", "Shotgun Shell", "#c03030", 1.5)):
    item(_a, _n, "ammo", value=_v, sprite=spr(_a if _a in ("arrow", "bolt") else "ammo", _hex, "#404040"), tags=["ammo"])
# armour pieces live in the clothing system (see clothing.py) but plain shields are items
item("wooden_shield", "Wooden Shield", "weapon", stack=1, value=8, sprite=spr("shield", "#9a7a48", "#6a6a6a"), tags=["shield"],
     weapon={"dmg": 2, "type": "blunt", "skill": "melee", "reach": 2.2, "speed": 0.8, "block": 0.5})

# ---------------------------------------------------------------------------
# food and drink
def food(key, name, nut, hyd=0, value=1.0, sprite=None, tags=(), **f):
    fd = {"nutrition": nut, "hydration": hyd}
    fd.update(f)
    item(key, name, "food", value=value, sprite=sprite or spr("lump", "#a07040"), tags=["food"] + list(tags), food=fd)


for _m, _n, _raw, _cook, _v in (("beef", "Beef", "#c04040", "#7a4028", 3), ("pork", "Pork", "#e08080", "#a05a3a", 2.5),
                                ("mutton", "Mutton", "#c05050", "#8a4a30", 2.5), ("chicken", "Chicken", "#f0b0a0", "#c08040", 2),
                                ("venison", "Venison", "#a03030", "#6a3420", 3.5), ("rabbit", "Rabbit", "#d08080", "#9a5a3a", 1.5)):
    food("raw_" + _m, "Raw " + _n, 3, value=_v, sprite=spr("meat", _raw, "#f0e0e0"), tags=["meat", "raw"], poison=0.15)
    food("cooked_" + _m, "Cooked " + _n, 8, value=_v * 2, sprite=spr("meat", _cook, "#e0c0a0"), tags=["meat", "cooked"])
for _f, _n, _hex, _v in (("trout", "Trout", "#9ab0c0", 2), ("cod", "Cod", "#c0b0a0", 2), ("salmon", "Salmon", "#e08070", 3),
                         ("eel", "Eel", "#5a6a50", 3), ("catfish", "Catfish", "#8a8a6a", 2)):
    food("raw_" + _f, "Raw " + _n, 2, value=_v, sprite=spr("fish", _hex, "#404040"), tags=["fish", "raw"], poison=0.1)
    food("cooked_" + _f, "Cooked " + _n, 7, value=_v * 2, sprite=spr("fish", "#c09050", "#6a4020"), tags=["fish", "cooked"])
food("egg", "Egg", 2, value=0.5, sprite=spr("egg", "#f4ecd8"), tags=["egg", "farm"])
food("boiled_egg", "Boiled Egg", 5, value=1.2, sprite=spr("egg", "#ffffff", "#f0c020"), tags=["egg", "cooked"])
food("bread", "Bread", 6, value=2, sprite=spr("bread", "#c89050", "#8a5a28"), tags=["baked"])
food("rye_bread", "Rye Bread", 7, value=2.5, sprite=spr("bread", "#8a5a30", "#5a3a18"), tags=["baked"])
food("sweet_roll", "Sweet Roll", 5, value=3, sprite=spr("bun", "#e0b070", "#f0f0f0"), tags=["baked", "sweet"])
food("apple_pie", "Apple Pie", 10, value=6, sprite=spr("pie", "#d8a060", "#a04020"), tags=["baked", "sweet"])
food("meat_pie", "Meat Pie", 12, value=7, sprite=spr("pie", "#c89050", "#7a3a20"), tags=["baked"])
food("cake", "Cake", 14, value=12, sprite=spr("cake", "#f0e0d0", "#e05080"), tags=["baked", "sweet", "luxury"])
food("stew", "Hearty Stew", 14, 6, value=6, sprite=spr("bowl", "#8a5a30", "#c08040"), tags=["cooked"])
food("mushroom_soup", "Mushroom Soup", 10, 6, value=4, sprite=spr("bowl", "#8a5a30", "#c0a080"), tags=["cooked"])
food("porridge", "Porridge", 8, 4, value=1.5, sprite=spr("bowl", "#8a5a30", "#e8dcc0"), tags=["cooked", "cheap"])
food("cheese_wheel", "Cheese Wheel", 18, value=14, stack=16, sprite=spr("cheese", "#f0d050", "#c0a020"), tags=["dairy", "creamery"])
for _ch, _n, _hex in (("cheddar", "Cheddar", "#f0b030"), ("brie", "Brie", "#f4eedc"), ("blue_cheese", "Blue Cheese", "#d8e0e8"),
                      ("goat_cheese", "Goat Cheese", "#fafaf0")):
    food(_ch, _n, 6, value=4, sprite=spr("cheese_wedge", _hex, "#a08040"), tags=["dairy", "creamery"])
food("butter", "Butter", 4, value=2, sprite=spr("bar", "#f8e070", "#d0b040"), tags=["dairy"])
food("milk_bottle", "Bottle of Milk", 4, 14, value=2, sprite=spr("bottle", "#fafafa", "#c0c0c0"), tags=["dairy", "drink"])
food("honey_jar", "Jar of Honey", 6, value=5, sprite=spr("jar", "#f0b030", "#c08010"), tags=["apiary", "sweet"])
food("apple", "Apple", 4, 2, value=0.6, sprite=spr("apple", "#d02a2a", "#40802a"), tags=["fruit"])
food("pear", "Pear", 4, 2, value=0.7, sprite=spr("pear", "#c0c040", "#40802a"), tags=["fruit"])
food("berries", "Wild Berries", 2, 1, value=0.4, sprite=spr("berries", "#6020a0", "#40802a"), tags=["fruit", "forage"])
food("grapes", "Grapes", 3, 2, value=1.0, sprite=spr("berries", "#6a2a8a", "#40802a"), tags=["fruit"])
food("melon_slice", "Melon Slice", 2, 4, value=0.5, sprite=spr("slice", "#e04040", "#40a040"), tags=["fruit"])
for _v, _n, _hex in (("carrot", "Carrot", "#f08020"), ("potato", "Potato", "#c8a060"), ("cabbage", "Cabbage", "#80c060"),
                     ("tomato", "Tomato", "#e03020"), ("onion", "Onion", "#d8b080"), ("pumpkin_slice", "Pumpkin", "#f09020")):
    food(_v, _n, 3, 1, value=0.6, sprite=spr(_v if _v in ("carrot", "potato", "tomato") else "veg", _hex, "#40802a"), tags=["vegetable", "crop"])
food("baked_potato", "Baked Potato", 6, value=1.5, sprite=spr("potato", "#a87840", "#6a4a20"), tags=["cooked"])
food("wheat", "Wheat", 1, value=0.4, sprite=spr("wheat", "#e0c060", "#a08030"), tags=["grain", "crop"])
food("barley", "Barley", 1, value=0.4, sprite=spr("wheat", "#d8c080", "#a09050"), tags=["grain", "crop"])
food("hops", "Hops", 0, value=0.6, sprite=spr("hops", "#90c050"), tags=["crop", "brewing"])
item("flour", "Flour", "material", value=1.0, sprite=spr("sack", "#f4f0e8", "#a09070"), tags=["baking"])
item("sugar", "Sugar", "material", value=1.5, sprite=spr("dust", "#ffffff", "#e0e0e0"), tags=["baking", "sweet"])
item("coffee_beans", "Coffee Beans", "material", value=2.0, sprite=spr("beans", "#5a3418"), tags=["crop", "stimulant"])
item("tobacco_leaf", "Tobacco Leaf", "material", value=2.0, sprite=spr("leaf", "#8a7030"), tags=["crop", "vice"])
item("spices", "Spices", "material", value=4.0, sprite=spr("dust", "#c05020", "#e0a040"), tags=["exotic", "spice"])
item("tea_leaves", "Tea Leaves", "material", value=2.0, sprite=spr("leaf", "#4a7a30"), tags=["crop"])
food("mushroom_red_item", "Red Cap Mushroom", 1, value=0.5, sprite=spr("mushroom", "#d02020", "#f0f0f0"), tags=["mushroom", "forage"],
     poison=0.6, nausea=0.5)
food("mushroom_brown_item", "Brown Mushroom", 2, value=0.4, sprite=spr("mushroom", "#8a6040", "#e0d0b0"), tags=["mushroom", "forage"])
food("glowcap", "Glowcap", 1, value=3.0, sprite=spr("mushroom", "#40e0d0", "#a0f0f0"), tags=["mushroom", "rare"], hallucinogen=0.5)
for _d, _n, _alc, _hex, _v, _spr in (("ale", "Ale", 0.05, "#c08a30", 2, "mug"), ("beer", "Lager", 0.05, "#e0c040", 2, "mug"),
                                     ("stout", "Stout", 0.07, "#2a1a10", 3, "mug"), ("mead", "Mead", 0.12, "#f0b030", 5, "bottle"),
                                     ("wine", "Red Wine", 0.13, "#7a1030", 8, "bottle"), ("white_wine", "White Wine", 0.12, "#f0e8a0", 8, "bottle"),
                                     ("mushroom_wine", "Mushroom Wine", 0.14, "#6a4a7a", 14, "goblet_full"),
                                     ("whiskey", "Whiskey", 0.4, "#b07020", 15, "bottle"), ("vodka", "Vodka", 0.4, "#e8f0f8", 12, "bottle"),
                                     ("rum", "Rum", 0.4, "#8a4a20", 12, "bottle"), ("cider", "Cider", 0.06, "#f0c060", 3, "bottle"),
                                     ("moonshine", "Moonshine", 0.55, "#f0f0e0", 6, "jug_drink")):
    food(_d, _n, 1, 10, value=_v, sprite=spr(_spr, _hex, "#806040"), tags=["drink", "alcohol"], alcohol=_alc)
food("water_flask", "Flask of Water", 0, 20, value=0.3, sprite=spr("flask", "#4080d0", "#9a7a48"), tags=["drink"])
food("coffee", "Coffee", 0, 10, value=2, sprite=spr("cup", "#3a2010", "#f0f0f0"), tags=["drink", "stimulant"], stimulant=0.4)
food("tea", "Tea", 0, 12, value=1.5, sprite=spr("cup", "#a07030", "#f0f0f0"), tags=["drink"], calm=0.2)
food("juice", "Fruit Juice", 2, 14, value=2, sprite=spr("bottle", "#f09020", "#c0c0c0"), tags=["drink"])
food("ration", "Ration Pack", 10, 4, value=5, sprite=spr("box", "#6a7a4a", "#3a4a2a"), tags=["modern", "preserved"])
food("canned_beans", "Canned Beans", 8, 2, value=3, sprite=spr("can", "#c0c0c8", "#c03030"), tags=["modern", "preserved", "cheap"])

# ---------------------------------------------------------------------------
# medicine, potions and poisons (effects map onto the physiology model)
def potion(key, name, effects, value, colors, tags=(), cat="potion"):
    item(key, name, cat, stack=16, value=value, sprite=spr("potion", *colors), tags=["potion"] + list(tags), potion={"effects": effects})


potion("bandage", "Bandage", [("stop_bleeding", 0.6, 0), ("heal_part", 6, 0)], 3, ("#f0f0f0", "#c02020"), ("medical",), cat="medical")
ITEMS["bandage"]["sprite"] = spr("bandage", "#f4f4f0", "#c02020")
potion("tourniquet", "Tourniquet", [("stop_bleeding", 1.0, 0)], 6, ("#7a4a28", "#c02020"), ("medical",), cat="medical")
ITEMS["tourniquet"]["sprite"] = spr("rope", "#7a4a28", "#c02020")
potion("splint", "Splint", [("set_fracture", 1.0, 0)], 4, ("#c0a070", "#f0f0f0"), ("medical",), cat="medical")
ITEMS["splint"]["sprite"] = spr("stick", "#c0a070", "#f0f0f0")
potion("healing_salve", "Healing Salve", [("heal", 18, 0), ("pain", -0.2, 60)], 12, ("#60b060", "#305030"), ("medical", "alchemy"))
potion("laudanum", "Laudanum", [("pain", -0.7, 300), ("sedation", 0.4, 300), ("addiction", 0.1, 0)], 15, ("#8a4020", "#402010"), ("medical", "opiate"))
potion("smelling_salts", "Smelling Salts", [("wake", 1.0, 0)], 6, ("#f0f0f0", "#80a0c0"), ("medical",))
potion("antidote", "Antidote", [("cure_poison", 1.0, 0)], 20, ("#40c0a0", "#206050"), ("medical", "alchemy"))
potion("stimulant_tonic", "Stimulant Tonic", [("stamina", 0.6, 180), ("stimulant", 0.5, 180)], 14, ("#e0e040", "#808020"), ("alchemy",))
potion("sleeping_draught", "Sleeping Draught", [("sedation", 0.9, 240)], 12, ("#6060c0", "#303060"), ("alchemy",))
potion("vigor_potion", "Potion of Vigor", [("heal", 30, 0), ("stamina", 1.0, 120)], 30, ("#e03030", "#801010"), ("alchemy", "rare"))
potion("calm_potion", "Calming Elixir", [("calm", 0.7, 300), ("fear", -0.5, 300)], 16, ("#80c0f0", "#305080"), ("alchemy",))
potion("night_eye", "Night Eye Tincture", [("night_vision", 1.0, 400)], 22, ("#204060", "#40e0d0"), ("alchemy",))
potion("love_philter", "Love Philter", [("attraction", 0.4, 300)], 40, ("#f070a0", "#a02050"), ("alchemy", "sketchy"))
potion("nightshade_extract", "Nightshade Extract", [("poison", 0.7, 0), ("hallucinogen", 0.4, 200)], 25, ("#3a1a4a", "#6a2a8a"),
       ("poison", "sketchy"))
potion("arsenic", "Arsenic Powder", [("poison", 0.9, 0), ("nausea", 0.8, 300)], 30, ("#f0f0f0", "#a0a0a0"), ("poison", "sketchy"))
potion("hemlock", "Hemlock Draught", [("poison", 0.8, 0), ("paralysis", 0.6, 120)], 30, ("#90b070", "#405030"), ("poison", "sketchy"))
potion("snake_venom", "Snake Venom", [("poison", 0.6, 0), ("bleed_risk", 0.5, 120), ("pain", 0.4, 120)], 28, ("#c0e040", "#507020"),
       ("poison", "sketchy"))
potion("emetic", "Emetic", [("nausea", 1.0, 30), ("purge", 1.0, 0)], 5, ("#a0a040", "#505020"), ("medical",))

# ---------------------------------------------------------------------------
# seeds, saplings, animal products
SEED_CROPS = ["wheat", "carrot", "potato", "flax", "cabbage", "grape", "hops", "cotton", "barley", "tomato", "coffee", "tobacco"]
for _c in SEED_CROPS:
    item("seed_" + _c, _c.capitalize() + " Seeds", "seed", value=0.3, sprite=spr("seeds", "#a08040", "#60a040"), tags=["seed", "farm"],
         seed={"plant": "crop", "crop": _c, "block": B.CROPS[_c]})
item("seed_flower", "Flower Seeds", "seed", value=1.0, sprite=spr("seeds", "#a08040", "#e070a0"), tags=["seed", "flower", "genetic"],
     seed={"plant": "flower", "block": B.bid("flower")})
for _t in ("oak", "birch", "pine", "jungle", "acacia", "dark"):
    item("sapling_" + _t, _t.capitalize() + " Sapling", "seed", value=1.0, sprite=spr("sapling", "#40802a", "#7a5a32"),
         tags=["seed", "tree", "genetic"], seed={"plant": "tree", "tree": _t, "block": B.bid("sapling")})
for _t, _c in (("maple", "#b0402a"), ("cherry", "#e8a0c0"), ("spruce", "#2f5a44"), ("palm", "#4a8a30"), ("willow", "#6a9a3c"),
               ("redwood", "#336230")):
    item("sapling_" + _t, _t.capitalize() + " Sapling", "seed", value=1.5, sprite=spr("sapling", _c, "#7a5a32"),
         tags=["seed", "tree", "genetic"], seed={"plant": "tree", "tree": _t, "block": B.bid("sapling")})
item("flower_item", "Flower", "material", value=1.0, sprite=spr("flower", "#e070a0", "#40802a"), tags=["flower", "genetic", "gift"])
item("bouquet", "Bouquet", "goods", stack=1, value=8.0, sprite=spr("bouquet", "#e070a0", "#40802a"), tags=["flower", "gift", "romance"])
item("wreath", "Flower Wreath", "goods", stack=1, value=10.0, sprite=spr("wreath", "#e0a0c0", "#40802a"), tags=["flower", "gift"])
item("milk", "Milk", "food", value=1.0, sprite=spr("bottle", "#fafafa"), tags=["dairy"], food={"nutrition": 3, "hydration": 12})

# ---------------------------------------------------------------------------
# trinkets, valuables and sketchy goods (pawnshops)
item("ring_gold", "Gold Ring", "valuable", stack=8, value=45, sprite=spr("ring", "#f0d040", "#ffffff"), tags=["jewelry", "luxury", "gift"])
item("ring_silver", "Silver Ring", "valuable", stack=8, value=25, sprite=spr("ring", "#e8ecf0", "#ffffff"), tags=["jewelry", "gift"])
item("engagement_ring", "Engagement Ring", "valuable", stack=1, value=180, sprite=spr("ring", "#f0d040", "#a0f0f0"),
     tags=["jewelry", "luxury", "romance", "gift"])
item("necklace", "Necklace", "valuable", stack=8, value=60, sprite=spr("necklace", "#f0d040", "#d01838"), tags=["jewelry", "luxury", "gift"])
item("pendant", "Locket", "valuable", stack=8, value=35, sprite=spr("necklace", "#e8ecf0", "#a0a0a0"), tags=["jewelry", "gift", "sentimental"])
item("stolen_watch", "Pocket Watch (scratched)", "valuable", stack=1, value=18, sprite=spr("watch", "#a09060", "#e0e0e0"),
     tags=["sketchy", "stolen", "luxury"])
item("stolen_jewelry", "Bag of Loose Jewelry", "valuable", stack=4, value=70, sprite=spr("sack", "#5a4a3a", "#f0d040"), tags=["sketchy", "stolen"])
item("contraband", "Unmarked Package", "valuable", stack=8, value=40, sprite=spr("box", "#8a7a5a", "#3a3a3a"), tags=["sketchy", "contraband"])
item("forged_papers", "Forged Papers", "book", stack=4, value=50, sprite=spr("sheet", "#e8dcc0", "#a02020"), tags=["sketchy", "crime"])
item("dice", "Loaded Dice", "valuable", stack=8, value=4, sprite=spr("dice", "#f0f0f0", "#202020"), tags=["sketchy", "gambling"])
item("cards", "Deck of Cards", "goods", stack=8, value=3, sprite=spr("cards", "#f0f0f0", "#c02020"), tags=["gambling", "leisure"])
item("lute", "Lute", "instrument", stack=1, value=40, sprite=spr("lute", "#a07040", "#5a3a20"), tags=["instrument", "music"])
item("fiddle", "Fiddle", "instrument", stack=1, value=50, sprite=spr("fiddle", "#8a4a20", "#2a1a10"), tags=["instrument", "music"])
item("flute", "Flute", "instrument", stack=1, value=20, sprite=spr("flute", "#c0a070"), tags=["instrument", "music"])
item("drum", "Hand Drum", "instrument", stack=1, value=25, sprite=spr("drum", "#a07040", "#f0e0c0"), tags=["instrument", "music"])
item("toy_doll", "Rag Doll", "goods", stack=4, value=4, sprite=spr("doll", "#e0b090", "#c03030"), tags=["toy", "child", "gift"])
item("toy_horse", "Wooden Horse", "goods", stack=4, value=5, sprite=spr("toy_horse", "#9a7a48"), tags=["toy", "child", "gift"])
item("cigarettes", "Cigarettes", "goods", stack=20, value=2, sprite=spr("box", "#f0f0f0", "#c03030"), tags=["vice", "modern"])
item("pipe_tobacco", "Pipe Tobacco", "goods", stack=20, value=3, sprite=spr("pouch", "#7a5a32"), tags=["vice"])
item("perfume", "Perfume", "goods", stack=8, value=20, sprite=spr("perfume", "#f0a0d0", "#e0c050"), tags=["luxury", "gift", "hygiene"])
item("makeup_kit", "Makeup Kit", "goods", stack=4, value=15, sprite=spr("box", "#f0c0d0", "#c06080"), tags=["luxury", "hygiene"])
item("smartphone", "Pocket Telephone", "goods", stack=1, value=200, sprite=spr("phone", "#202028", "#4080f0"), tags=["modern", "luxury"])
item("briefcase", "Briefcase", "goods", stack=1, value=60, sprite=spr("briefcase", "#3a2a1a", "#c0a040"), tags=["modern", "business"])
item("stock_certificate", "Stock Certificate", "book", stack=64, value=0, sprite=spr("scroll", "#f0e8d0", "#2a6a3a"), tags=["finance"])
item("deed", "Property Deed", "book", stack=1, value=0, sprite=spr("scroll", "#f0e8d0", "#a02020"), tags=["finance", "property"])
item("coin_purse", "Coin Purse", "valuable", stack=1, value=0, sprite=spr("pouch", "#7a4a28", "#f0d040"), tags=["money"])

# ---------------------------------------------------------------------------
# generation 2: the café, the noodle bar and the konbini, arcades, museums, the lost civilisation, explorers' kit
food("espresso", "Espresso", 0, 6, value=2.5, sprite=spr("cup", "#2a1408", "#f0f0f0"), tags=["drink", "stimulant", "cafe"], stimulant=0.5)
food("latte", "Latte", 2, 12, value=3.5, sprite=spr("cup", "#c69a6a", "#f4f0e8"), tags=["drink", "stimulant", "cafe"], stimulant=0.3)
food("hot_cocoa", "Hot Cocoa", 3, 12, value=3, sprite=spr("cup", "#6a3a20", "#f0e0d0"), tags=["drink", "cafe", "comfort"], calm=0.15)
food("croissant", "Croissant", 6, value=3, sprite=spr("bun", "#e0a850", "#a06a20"), tags=["baked", "cafe"])
food("muffin", "Blueberry Muffin", 6, value=2.5, sprite=spr("bun", "#c09060", "#4a3a8a"), tags=["baked", "cafe"])
food("ramen", "Bowl of Ramen", 11, 6, value=6, sprite=spr("bowl", "#f0d080", "#c03020"), tags=["cooked", "neo", "hot"])
food("onigiri", "Onigiri", 6, value=2, sprite=spr("lump", "#f4f4f0", "#1a2a1a"), tags=["neo", "cheap"])
food("instant_noodles", "Instant Noodles", 7, 4, value=2, sprite=spr("can", "#f0e0a0", "#d03030"), tags=["modern", "preserved", "cheap", "neo"])
food("bottled_tea", "Bottled Green Tea", 0, 16, value=1.5, sprite=spr("bottle", "#9ad080", "#c0c0c0"), tags=["drink", "modern"])
item("arcade_token", "Arcade Token", "valuable", stack=64, value=1.0, sprite=spr("ring", "#e0c040", "#a08020"), tags=["leisure", "modern"])
item("museum_ticket", "Museum Ticket", "book", stack=16, value=2.0, sprite=spr("sheet", "#f0e8d0", "#3a6a8a"), tags=["leisure"])
item("ancient_relic", "Ancient Relic", "valuable", stack=4, value=120, sprite=spr("gem", "#a0e8ff", "#c0a050"), tags=["relic", "ancient", "luxury"])
item("glyph_tablet", "Glyph Tablet", "book", stack=4, value=60, sprite=spr("sheet", "#9a9a90", "#d0b050"), tags=["relic", "ancient", "history"])
item("field_journal", "Field Journal", "book", stack=1, value=4, sprite=spr("book", "#6a4a2a", "#d8c8a0"), tags=["explorer"])
item("expedition_pack", "Expedition Pack", "goods", stack=1, value=18, sprite=spr("sack", "#6a5a3a", "#3a4a2a"), tags=["explorer", "camp"])


def get(key):
    return ITEMS.get(key)


def name_of(inst):
    if inst is None:
        return ""
    d = ITEMS.get(inst["k"])
    nm = inst.get("name") or (d["name"] if d else inst["k"])
    return nm


def stack_size(key):
    d = ITEMS.get(key)
    return d["stack"] if d else 1


def value_of(inst):
    d = ITEMS.get(inst["k"])
    base = (d["value"] if d else 1.0)
    if "value" in inst:
        base = inst["value"]
    q = inst.get("q")
    if q:
        base *= {1: 1.0, 2: 0.78, 3: 0.55, 4: 0.33, 5: 0.15}.get(q, 0.5)
    return base


def block_item(bid):
    return "b:" + B.block_name(bid)


def make(key, n=1, **kw):
    inst = {"k": key, "n": int(n)}
    inst.update(kw)
    d = ITEMS.get(key)
    if d and d["cat"] in ("tool", "weapon") and "d" not in inst:
        t = d.get("tool") or {}
        inst["d"] = t.get("dur", 200)
    return inst


def client_registry():
    out = {}
    for k in ORDER:
        d = ITEMS[k]
        out[k] = {"name": d["name"], "cat": d["cat"], "stack": d["stack"], "value": round(d["value"], 2), "sprite": d["sprite"],
                  "block": d.get("block"), "tags": d["tags"][:8], "tool": d.get("tool"), "weapon": d.get("weapon"),
                  "food": d.get("food"), "potion": d.get("potion"), "seed": d.get("seed")}
    return out
