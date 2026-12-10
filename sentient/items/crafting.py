"""Recipes: the hand-crafting grid (2x2) and every profession station.

A station is a specialised crafting table: the player can use any station
they are allowed to (their own, a public one, or by paying the owner), and
NPC workers use their own station to produce the goods their store sells.
Stations have tiers: refining materials and gaining skill lets the owner
upgrade the block (tier 2, 3), unlocking better and more efficient recipes.
"""
from . import items as I
from ..world import blocks as B

RECIPES = []
BY_ID = {}


def R(rid, out, inputs, station=None, tier=1, time=4.0, skill="crafting", n=1, tags=()):
    r = {"id": rid, "out": out, "n": n, "in": dict(inputs), "station": station, "tier": tier, "time": time, "skill": skill,
         "tags": list(tags)}
    RECIPES.append(r)
    BY_ID[rid] = r
    return r


# ---------------------------------------------------------------------------
# hand crafting (2x2 grid: at most 4 input stacks)
for wood in ("oak", "birch", "pine", "jungle", "acacia", "dark"):
    R("planks_" + wood, "b:planks_" + wood, {"b:log_" + wood: 1}, n=4, time=1.0)
R("sticks", "stick", {"b:planks_oak": 2}, n=4, time=1.0)
R("sticks_birch", "stick", {"b:planks_birch": 2}, n=4, time=1.0)
R("sticks_pine", "stick", {"b:planks_pine": 2}, n=4, time=1.0)
R("torch", "torch", {"stick": 1, "coal": 1}, n=4, time=1.0)
R("torch_charcoal", "torch", {"stick": 1, "charcoal": 1}, n=4, time=1.0)
R("bandage", "bandage", {"cloth_linen": 1}, n=2, time=2.0, skill="medicine")
R("bandage_cotton", "bandage", {"cloth_cotton": 1}, n=2, time=2.0, skill="medicine")
R("splint", "splint", {"stick": 2, "cloth_linen": 1}, time=2.0, skill="medicine")
R("tourniquet", "tourniquet", {"rope": 1, "stick": 1}, time=2.0, skill="medicine")
R("rope", "rope", {"flax_fiber": 3}, time=2.0)
R("thread", "thread", {"wool": 1}, n=2, time=1.5)
R("thread_cotton", "thread", {"cotton_boll": 1}, n=2, time=1.5)
R("bouquet", "bouquet", {"flower_item": 3}, time=2.0, skill="farming")
R("wreath", "wreath", {"flower_item": 4}, time=3.0, skill="farming")
R("club", "club", {"b:log_oak": 1}, time=2.0)
R("wood_axe", "wood_axe", {"b:planks_oak": 2, "stick": 2}, time=3.0)
R("wood_pickaxe", "wood_pickaxe", {"b:planks_oak": 2, "stick": 2}, time=3.0)
R("wood_shovel", "wood_shovel", {"b:planks_oak": 1, "stick": 2}, time=3.0)
R("wood_hoe", "wood_hoe", {"b:planks_oak": 2, "stick": 1}, time=3.0)
R("stone_axe", "stone_axe", {"b:cobblestone": 2, "stick": 2}, time=3.0)
R("stone_pickaxe", "stone_pickaxe", {"b:cobblestone": 2, "stick": 2}, time=3.0)
R("stone_shovel", "stone_shovel", {"b:cobblestone": 1, "stick": 2}, time=3.0)
R("stone_hoe", "stone_hoe", {"b:cobblestone": 2, "stick": 1}, time=3.0)
R("stone_knife", "stone_knife", {"flint": 1, "stick": 1}, time=2.0)
R("crafting_chest", "b:chest", {"b:planks_oak": 4}, time=3.0)
R("door", "b:door_wood", {"b:planks_oak": 4}, time=3.0)
R("fence", "b:fence_oak", {"b:planks_oak": 2, "stick": 2}, n=3, time=2.0)
R("ladder", "b:ladder", {"stick": 4}, n=3, time=2.0)
R("sign", "b:sign", {"b:planks_oak": 2, "stick": 1}, time=2.0)
R("table", "b:table", {"b:planks_oak": 3, "stick": 1}, time=3.0)
R("chair", "b:chair", {"b:planks_oak": 2, "stick": 2}, time=3.0)
R("bed_straw", "b:bed_straw", {"wheat": 3, "b:planks_oak": 1}, time=3.0)
R("campfire_brazier", "b:brazier", {"b:cobblestone": 3, "coal": 1}, time=3.0)
R("cobble_from_rocks", "b:cobblestone", {"rock": 4}, time=1.5)
R("bucket", "bucket", {"iron_ingot": 3}, time=2.0)
R("paper_note", "note", {"paper": 1, "ink": 1}, time=1.0, skill="speech")
R("rock_from_pebbles", "rock", {"pebble": 2}, time=1.0)

# ---------------------------------------------------------------------------
# stations
S = R
# smithing anvil: metals -> tools/weapons; tiers unlock bronze/iron/steel work
for mat, ingot, tier in (("copper", "copper_ingot", 1), ("bronze", "bronze_ingot", 1), ("iron", "iron_ingot", 2), ("steel", "steel_ingot", 3)):
    for kind, n_ing, n_stick in (("pickaxe", 3, 2), ("axe", 3, 2), ("shovel", 1, 2), ("hoe", 2, 2), ("knife", 1, 1), ("hammer", 2, 1),
                                 ("saw", 2, 1), ("sickle", 2, 1), ("shears", 2, 0)):
        inp = {ingot: n_ing}
        if n_stick:
            inp["stick"] = n_stick
        S("%s_%s" % (mat, kind), "%s_%s" % (mat, kind), inp, "smithing_anvil", tier, 6.0 + tier * 2, "smithing")
S("nails", "nails", {"iron_ingot": 1}, "smithing_anvil", 1, 3.0, "smithing", n=12)
S("iron_bars_blk", "b:iron_bars", {"iron_ingot": 2}, "smithing_anvil", 1, 4.0, "smithing", n=4)
S("chain", "b:chain", {"iron_ingot": 1}, "smithing_anvil", 1, 3.0, "smithing", n=3)
S("short_sword", "short_sword", {"iron_ingot": 2, "leather": 1}, "smithing_anvil", 2, 10.0, "smithing")
S("long_sword", "long_sword", {"steel_ingot": 3, "leather": 1}, "smithing_anvil", 3, 14.0, "smithing")
S("dagger", "dagger", {"iron_ingot": 1, "leather": 1}, "smithing_anvil", 1, 6.0, "smithing")
S("mace", "mace", {"iron_ingot": 3, "stick": 1}, "smithing_anvil", 2, 10.0, "smithing")
S("war_axe", "war_axe", {"steel_ingot": 3, "stick": 2}, "smithing_anvil", 3, 12.0, "smithing")
S("spear", "spear", {"iron_ingot": 1, "stick": 3}, "smithing_anvil", 1, 6.0, "smithing")
S("sledgehammer", "sledgehammer", {"iron_ingot": 4, "stick": 2}, "smithing_anvil", 2, 10.0, "smithing")
S("crowbar", "crowbar", {"iron_ingot": 2}, "smithing_anvil", 1, 5.0, "smithing")
S("iron_block", "b:iron_block", {"iron_ingot": 9}, "smithing_anvil", 1, 6.0, "smithing")
S("lantern_item", "lantern_item", {"iron_ingot": 1, "candle": 1, "glass_bottle": 1}, "smithing_anvil", 1, 5.0, "smithing")
# smelting happens at the kiln (and glass furnace for glass)
S("smelt_iron", "iron_ingot", {"raw_iron": 1, "coal": 1}, "kiln", 1, 5.0, "smithing")
S("smelt_iron_charcoal", "iron_ingot", {"raw_iron": 1, "charcoal": 1}, "kiln", 1, 5.0, "smithing")
S("smelt_copper", "copper_ingot", {"raw_copper": 1, "coal": 1}, "kiln", 1, 4.0, "smithing")
S("smelt_tin", "tin_ingot", {"raw_tin": 1, "coal": 1}, "kiln", 1, 4.0, "smithing")
S("smelt_gold", "gold_ingot", {"raw_gold": 1, "coal": 1}, "kiln", 2, 6.0, "smithing")
S("smelt_silver", "silver_ingot", {"raw_silver": 1, "coal": 1}, "kiln", 2, 6.0, "smithing")
S("alloy_bronze", "bronze_ingot", {"copper_ingot": 3, "tin_ingot": 1}, "kiln", 1, 6.0, "smithing", n=4)
S("alloy_brass", "brass_ingot", {"copper_ingot": 2, "tin_ingot": 1, "coal": 1}, "kiln", 2, 7.0, "smithing", n=3)
S("steel", "steel_ingot", {"iron_ingot": 2, "coal": 2}, "kiln", 3, 10.0, "smithing")
S("charcoal", "charcoal", {"b:log_oak": 1}, "kiln", 1, 4.0, "crafting", n=2)
S("bricks_item", "brick", {"clay_ball": 1}, "kiln", 1, 3.0, "crafting", n=2)
S("bricks_block", "b:bricks", {"brick": 4}, "kiln", 1, 3.0, "building")
S("terracotta", "b:terracotta", {"b:clay": 1}, "kiln", 1, 4.0, "crafting")
S("quicklime", "lime", {"b:limestone": 1, "coal": 1}, "kiln", 1, 4.0, "crafting", n=2)
S("nuggets_gold", "gold_nugget", {"gold_ingot": 1}, "kiln", 1, 2.0, "smithing", n=9)
# glass
S("glass", "b:glass", {"sand_pile": 2, "coal": 1}, "glass_furnace", 1, 4.0, "crafting", n=2)
S("glass_from_sand", "b:glass", {"b:sand": 1, "coal": 1}, "glass_furnace", 1, 4.0, "crafting")
S("glass_bottle", "glass_bottle", {"b:glass": 1}, "glass_furnace", 1, 3.0, "crafting", n=3)
S("glass_goblet", "glass_goblet", {"b:glass": 1}, "glass_furnace", 2, 5.0, "crafting", n=2)
S("fine_goblet", "goblet", {"gold_ingot": 1, "b:glass": 1}, "glass_furnace", 3, 9.0, "crafting")
S("stained_glass", "b:stained_glass", {"b:glass": 2, "dye_blue": 1, "dye_red": 1}, "glass_furnace", 2, 6.0, "crafting", n=2)
S("lens", "lens", {"b:glass": 1}, "glass_furnace", 2, 6.0, "crafting")
S("window_frame", "b:window_frame", {"b:glass": 1, "stick": 2}, "glass_furnace", 1, 3.0, "crafting")
# carpentry
for wood in ("oak", "birch", "pine", "dark"):
    S("slab_" + wood, "b:slab_oak" if wood != "dark" else "b:slab_dark", {"b:planks_" + wood: 3}, "carpentry_bench", 1, 2.0, "crafting", n=6)
S("stairs_oak", "b:stairs_oak", {"b:planks_oak": 6}, "carpentry_bench", 1, 3.0, "crafting", n=4)
S("chest", "b:chest", {"b:planks_oak": 6}, "carpentry_bench", 1, 3.0, "crafting")
S("barrel", "b:barrel", {"b:planks_oak": 5, "iron_ingot": 1}, "carpentry_bench", 1, 4.0, "crafting")
S("crate", "b:crate", {"b:planks_pine": 4}, "carpentry_bench", 1, 3.0, "crafting")
S("bookshelf", "b:bookshelf", {"b:planks_oak": 6, "book_blank": 3}, "carpentry_bench", 2, 6.0, "crafting")
S("wardrobe", "b:wardrobe", {"b:planks_dark": 6, "nails": 4}, "carpentry_bench", 2, 6.0, "crafting")
S("table_fancy", "b:table_fancy", {"b:planks_dark": 4, "nails": 2, "brass_ingot": 1}, "carpentry_bench", 3, 8.0, "crafting")
S("chair_fancy", "b:chair_fancy", {"b:planks_dark": 3, "cloth_velvet": 1}, "carpentry_bench", 3, 7.0, "crafting")
S("sofa", "b:sofa", {"b:planks_oak": 3, "cloth_wool": 3}, "carpentry_bench", 2, 7.0, "crafting")
S("bed_red", "b:bed_red", {"b:planks_oak": 3, "wool": 3, "dye_red": 1}, "carpentry_bench", 1, 6.0, "crafting")
S("bed_blue", "b:bed_blue", {"b:planks_oak": 3, "wool": 3, "dye_blue": 1}, "carpentry_bench", 1, 6.0, "crafting")
S("door_dark", "b:door_dark", {"b:planks_dark": 6, "nails": 2}, "carpentry_bench", 1, 4.0, "crafting")
S("bow", "bow", {"stick": 3, "thread": 3}, "fletcher_table", 1, 6.0, "crafting")
S("crossbow", "crossbow", {"b:planks_oak": 2, "iron_ingot": 2, "thread": 2, "spring": 1}, "fletcher_table", 2, 9.0, "crafting")
S("arrows", "arrow", {"stick": 1, "flint": 1, "feather": 1}, "fletcher_table", 1, 3.0, "crafting", n=4)
S("bolts", "bolt", {"stick": 1, "iron_nugget": 1, "feather": 1}, "fletcher_table", 2, 3.0, "crafting", n=4)
S("fishing_rod", "fishing_rod", {"stick": 3, "thread": 2}, "fletcher_table", 1, 4.0, "crafting")
S("shield", "wooden_shield", {"b:planks_oak": 4, "iron_ingot": 1}, "carpentry_bench", 1, 6.0, "crafting")
S("toy_horse", "toy_horse", {"b:planks_oak": 1}, "carpentry_bench", 1, 3.0, "crafting")
S("lute", "lute", {"b:planks_oak": 3, "thread": 4}, "carpentry_bench", 2, 10.0, "music")
S("fiddle", "fiddle", {"b:planks_dark": 2, "thread": 4}, "carpentry_bench", 2, 10.0, "music")
S("flute", "flute", {"b:planks_birch": 1}, "carpentry_bench", 1, 4.0, "music")
S("drum", "drum", {"b:planks_oak": 2, "leather": 1}, "carpentry_bench", 1, 5.0, "music")
# textiles
S("linen", "cloth_linen", {"flax_fiber": 3}, "loom", 1, 4.0, "crafting")
S("cotton_cloth", "cloth_cotton", {"cotton_boll": 3}, "loom", 1, 4.0, "crafting")
S("wool_cloth", "cloth_wool", {"wool": 3}, "loom", 1, 4.0, "crafting")
S("canvas", "cloth_canvas", {"flax_fiber": 4}, "loom", 1, 5.0, "crafting")
S("denim", "cloth_denim", {"cotton_boll": 3, "dye_blue": 1}, "loom", 2, 5.0, "crafting")
S("velvet", "cloth_velvet", {"cloth_cotton": 2, "dye_purple": 1}, "loom", 3, 7.0, "crafting")
S("silk_cloth", "cloth_silk", {"thread": 6}, "loom", 3, 8.0, "crafting")
S("wool_block", "b:wool_white", {"wool": 4}, "loom", 1, 2.0, "crafting")
for col in ("red", "blue", "green", "yellow", "black", "purple", "orange", "pink", "cyan", "gray", "brown"):
    S("dye_wool_" + col, "b:wool_" + col, {"b:wool_white": 1, "dye_" + col: 1}, "dye_vat", 1, 2.0, "crafting")
    S("carpet_" + col, "b:carpet_" + col, {"b:wool_" + col: 2}, "loom", 1, 2.0, "crafting", n=3)
# dyes from plants and minerals
S("dye_red", "dye_red", {"flower_item": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_yellow", "dye_yellow", {"flower_item": 1, "sulfur": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_blue", "dye_blue", {"flower_item": 1, "gem_quartz": 1}, "dye_vat", 1, 2.0, "crafting", n=4)
S("dye_green", "dye_green", {"dye_blue": 1, "dye_yellow": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_purple", "dye_purple", {"dye_blue": 1, "dye_red": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_orange", "dye_orange", {"dye_red": 1, "dye_yellow": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_pink", "dye_pink", {"dye_red": 1, "dye_white": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_black", "dye_black", {"charcoal": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_white", "dye_white", {"bone": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_brown", "dye_brown", {"coffee_beans": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_cyan", "dye_cyan", {"dye_blue": 1, "dye_green": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
S("dye_gray", "dye_gray", {"dye_black": 1, "dye_white": 1}, "dye_vat", 1, 2.0, "crafting", n=2)
# leather
S("tan_leather", "leather", {"hide": 1, "lye": 1}, "tanning_rack", 1, 6.0, "crafting")
S("leather_from_fur", "leather", {"fur": 1}, "tanning_rack", 1, 6.0, "crafting")
S("saddle", "saddle", {"leather": 4, "iron_ingot": 1}, "tanning_rack", 2, 8.0, "crafting")
S("leash", "leash", {"leather": 1, "rope": 1}, "tanning_rack", 1, 3.0, "crafting")
S("briefcase", "briefcase", {"leather": 3, "brass_ingot": 1}, "tanning_rack", 3, 8.0, "crafting")
# pottery
S("clay_pot", "clay_pot", {"clay_ball": 2}, "pottery_wheel", 1, 3.0, "crafting")
S("jug", "jug", {"clay_ball": 3}, "pottery_wheel", 1, 4.0, "crafting")
S("plate", "plate", {"clay_ball": 1, "dye_blue": 1}, "pottery_wheel", 2, 4.0, "crafting", n=2)
S("potted_plant", "b:potted_plant", {"clay_pot": 1, "flower_item": 1}, "pottery_wheel", 1, 2.0, "farming")
# food
S("bread", "bread", {"flour": 2}, "bakery_oven", 1, 5.0, "cooking", n=2)
S("rye_bread", "rye_bread", {"flour": 2, "barley": 1}, "bakery_oven", 1, 5.0, "cooking", n=2)
S("sweet_roll", "sweet_roll", {"flour": 1, "sugar": 1, "butter": 1}, "bakery_oven", 2, 5.0, "cooking", n=3)
S("apple_pie", "apple_pie", {"flour": 2, "apple": 3, "sugar": 1}, "bakery_oven", 2, 8.0, "cooking")
S("meat_pie", "meat_pie", {"flour": 2, "raw_beef": 1, "onion": 1}, "bakery_oven", 2, 8.0, "cooking")
S("cake", "cake", {"flour": 3, "sugar": 2, "egg": 2, "butter": 1}, "bakery_oven", 3, 12.0, "cooking")
S("baked_potato", "baked_potato", {"potato": 1}, "bakery_oven", 1, 3.0, "cooking")
for m in ("beef", "pork", "mutton", "chicken", "venison", "rabbit"):
    S("cook_" + m, "cooked_" + m, {"raw_" + m: 1}, "cooking_range", 1, 4.0, "cooking")
    S("butcher_" + m, "raw_" + m, {"raw_" + m: 1}, "butcher_block", 1, 2.0, "cooking", n=1)
for f in ("trout", "cod", "salmon", "eel", "catfish"):
    S("cook_" + f, "cooked_" + f, {"raw_" + f: 1}, "cooking_range", 1, 3.0, "cooking")
    S("fishmonger_" + f, "raw_" + f, {"raw_" + f: 1}, "fishmonger_table", 1, 1.5, "trade")
S("stew", "stew", {"raw_beef": 1, "potato": 1, "carrot": 1}, "cooking_range", 1, 8.0, "cooking", n=2)
S("mushroom_soup", "mushroom_soup", {"mushroom_brown_item": 2, "milk": 1}, "cooking_range", 1, 6.0, "cooking", n=2)
S("porridge", "porridge", {"barley": 2, "milk": 1}, "cooking_range", 1, 4.0, "cooking", n=2)
S("boiled_egg", "boiled_egg", {"egg": 1}, "cooking_range", 1, 2.0, "cooking")
S("coffee_drink", "coffee", {"coffee_beans": 1, "water_flask": 1}, "cooking_range", 1, 2.0, "cooking", n=2)
S("tea_drink", "tea", {"tea_leaves": 1, "water_flask": 1}, "cooking_range", 1, 2.0, "cooking", n=2)
S("juice", "juice", {"apple": 2}, "cooking_range", 1, 2.0, "cooking")
S("flour", "flour", {"wheat": 2}, "millstone", 1, 3.0, "farming")
S("flour_barley", "flour", {"barley": 2}, "millstone", 1, 3.0, "farming")
S("sugar", "sugar", {"b:sugarcane": 2}, "millstone", 1, 3.0, "farming")
S("animal_feed", "animal_feed", {"wheat": 1, "barley": 1}, "millstone", 1, 2.0, "farming", n=3)
S("pulp", "pulp", {"b:log_birch": 1}, "millstone", 1, 3.0, "crafting", n=3)
S("cheddar", "cheddar", {"milk": 2, "salt": 1}, "cheese_press", 1, 6.0, "cooking", n=2)
S("brie", "brie", {"milk": 2}, "cheese_press", 2, 7.0, "cooking", n=2)
S("blue_cheese", "blue_cheese", {"milk": 2, "salt": 1, "mushroom_brown_item": 1}, "cheese_press", 3, 9.0, "cooking", n=2)
S("cheese_wheel", "cheese_wheel", {"milk": 6, "salt": 2}, "cheese_press", 2, 12.0, "cooking")
S("butter", "butter", {"milk": 2}, "cheese_press", 1, 4.0, "cooking", n=2)
S("milk_bottle", "milk_bottle", {"milk": 1, "glass_bottle": 1}, "cheese_press", 1, 1.0, "cooking")
# brewing (incl. mushroom wine, served in the finest goblets)
S("ale", "ale", {"barley": 2, "hops": 1}, "brewing_vat", 1, 8.0, "cooking", n=3)
S("beer", "beer", {"wheat": 2, "hops": 1}, "brewing_vat", 1, 8.0, "cooking", n=3)
S("stout", "stout", {"barley": 3, "hops": 1, "coffee_beans": 1}, "brewing_vat", 2, 10.0, "cooking", n=3)
S("mead", "mead", {"honey_jar": 1, "glass_bottle": 1}, "brewing_vat", 1, 10.0, "cooking")
S("wine", "wine", {"grapes": 4, "glass_bottle": 1}, "brewing_vat", 2, 12.0, "cooking")
S("white_wine", "white_wine", {"grapes": 4, "sugar": 1, "glass_bottle": 1}, "brewing_vat", 2, 12.0, "cooking")
S("mushroom_wine", "mushroom_wine", {"mushroom_brown_item": 3, "glowcap": 1, "sugar": 1, "glass_bottle": 1}, "brewing_vat", 2, 14.0,
  "cooking")
S("cider", "cider", {"apple": 4, "glass_bottle": 1}, "brewing_vat", 1, 9.0, "cooking")
S("whiskey", "whiskey", {"barley": 4, "glass_bottle": 1, "b:barrel": 0}, "brewing_vat", 3, 16.0, "cooking")
S("moonshine", "moonshine", {"wheat": 3, "sugar": 2, "jug": 1}, "brewing_vat", 1, 10.0, "cooking")
S("vodka", "vodka", {"potato": 5, "glass_bottle": 1}, "brewing_vat", 2, 14.0, "cooking")
S("tavern_serve_wine", "mushroom_wine", {"mushroom_wine": 1, "goblet": 0}, "tavern_bar", 1, 1.0, "speech")
S("tavern_ale", "ale", {"ale": 1}, "tavern_bar", 1, 1.0, "speech")
# alchemy and medicine
S("healing_salve", "healing_salve", {"flower_item": 2, "beeswax": 1}, "alchemy_table", 1, 6.0, "alchemy")
S("antidote", "antidote", {"glowcap": 1, "flower_item": 1, "glass_bottle": 1}, "alchemy_table", 2, 8.0, "alchemy")
S("laudanum", "laudanum", {"flower_item": 3, "wine": 1}, "alchemy_table", 2, 9.0, "alchemy")
S("smelling_salts", "smelling_salts", {"salt": 1, "lye": 1}, "alchemy_table", 1, 4.0, "alchemy")
S("stimulant_tonic", "stimulant_tonic", {"coffee_beans": 2, "honey_jar": 1, "glass_bottle": 1}, "alchemy_table", 1, 6.0, "alchemy")
S("sleeping_draught", "sleeping_draught", {"flower_item": 2, "milk": 1, "glass_bottle": 1}, "alchemy_table", 1, 6.0, "alchemy")
S("vigor_potion", "vigor_potion", {"gem_ruby": 1, "honey_jar": 1, "glass_bottle": 1}, "alchemy_table", 3, 12.0, "alchemy")
S("calm_potion", "calm_potion", {"tea_leaves": 2, "flower_item": 1, "glass_bottle": 1}, "alchemy_table", 1, 6.0, "alchemy")
S("night_eye", "night_eye", {"glowcap": 2, "glass_bottle": 1}, "alchemy_table", 2, 8.0, "alchemy")
S("love_philter", "love_philter", {"flower_item": 4, "honey_jar": 1, "glass_bottle": 1}, "alchemy_table", 3, 10.0, "alchemy")
S("nightshade", "nightshade_extract", {"berries": 4, "glass_bottle": 1}, "alchemy_table", 2, 8.0, "alchemy")
S("emetic", "emetic", {"mushroom_red_item": 1, "glass_bottle": 1}, "alchemy_table", 1, 4.0, "alchemy")
S("gunpowder", "gunpowder", {"saltpeter": 2, "sulfur": 1, "charcoal": 1}, "alchemy_table", 2, 6.0, "alchemy", n=3)
S("lye", "lye", {"ash_pile": 2, "water_flask": 1}, "soap_cauldron", 1, 4.0, "crafting")
S("soap", "soap", {"tallow": 1, "lye": 1}, "soap_cauldron", 1, 6.0, "crafting", n=2)
S("candle", "candle", {"beeswax": 1, "thread": 1}, "soap_cauldron", 1, 3.0, "crafting", n=3)
S("tallow_candle", "candle", {"tallow": 1, "thread": 1}, "soap_cauldron", 1, 3.0, "crafting", n=2)
S("tallow", "tallow", {"raw_beef": 1}, "soap_cauldron", 1, 3.0, "crafting", n=2)
S("plaster", "plaster_mix", {"lime": 1, "sand_pile": 1}, "soap_cauldron", 1, 3.0, "building", n=2)
S("plaster_block", "b:plaster_white", {"plaster_mix": 2, "b:cobblestone": 1}, "stonecutter", 1, 3.0, "building", n=2)
S("honey", "honey_jar", {"honeycomb": 2, "glass_bottle": 1}, "apiary_frame", 1, 4.0, "farming")
S("beeswax", "beeswax", {"honeycomb": 2}, "apiary_frame", 1, 3.0, "farming", n=2)
S("beehive", "b:beehive", {"b:planks_oak": 4, "honeycomb": 1}, "apiary_frame", 2, 8.0, "farming")
S("perfume", "perfume", {"flower_item": 4, "glass_bottle": 1, "beeswax": 1}, "alchemy_table", 2, 8.0, "alchemy")
# masonry
for blk, src, n in (("stone_bricks", "b:stone", 4), ("mossy_stone_bricks", "b:stone_bricks", 1), ("sandstone_bricks", "b:sandstone", 4),
                    ("marble_tiles", "b:marble", 4), ("polished_granite", "b:granite", 4), ("column_marble", "b:marble", 2),
                    ("slab_stone", "b:stone", 3), ("stairs_stone", "b:stone", 6), ("stone_wall", "b:cobblestone", 6),
                    ("cobble_road", "b:cobblestone", 2), ("terrazzo", "b:marble", 2)):
    S("mason_" + blk, "b:" + blk, {src: max(1, n // 2) if n <= 4 else n}, "stonecutter", 1, 3.0, "building", n=n)
S("statue", "b:statue", {"b:marble": 6}, "stonecutter", 3, 20.0, "building")
S("gravestone", "b:gravestone", {"b:stone": 2}, "stonecutter", 1, 6.0, "building")
S("well", "b:well", {"b:cobblestone": 8, "bucket": 1}, "stonecutter", 1, 10.0, "building")
S("fountain", "b:fountain", {"b:marble": 8, "pipe_section": 2}, "stonecutter", 3, 16.0, "building")
S("floodgate", "b:floodgate", {"iron_ingot": 4, "b:planks_oak": 2, "gear": 1}, "tinker_bench", 1, 8.0, "crafting")
# machines and tinkering
S("gear", "gear", {"iron_ingot": 1}, "tinker_bench", 1, 4.0, "crafting", n=2)
S("spring", "spring", {"steel_ingot": 1}, "tinker_bench", 2, 4.0, "crafting", n=3)
S("pipe_section", "pipe_section", {"copper_ingot": 1}, "tinker_bench", 1, 3.0, "crafting", n=2)
S("pipe_block", "b:pipe", {"pipe_section": 2}, "tinker_bench", 1, 2.0, "crafting")
S("wire", "wire", {"copper_ingot": 1}, "tinker_bench", 2, 3.0, "crafting", n=4)
S("clockwork", "clockwork", {"gear": 4, "spring": 2, "brass_ingot": 1}, "tinker_bench", 3, 14.0, "crafting")
S("pocket_watch", "pocket_watch", {"clockwork": 1, "gold_ingot": 1, "b:glass": 1}, "tinker_bench", 3, 16.0, "crafting")
S("compass", "compass", {"iron_ingot": 1, "b:glass": 1, "copper_ingot": 1}, "tinker_bench", 2, 8.0, "crafting")
S("spyglass", "spyglass", {"brass_ingot": 2, "lens": 2}, "tinker_bench", 2, 10.0, "crafting")
S("lamp_block", "b:lamp_block", {"wire": 2, "b:glass": 1, "iron_ingot": 1}, "tinker_bench", 3, 8.0, "crafting")
S("street_lamp", "b:street_lamp", {"iron_ingot": 3, "b:lamp_block": 1, "wire": 2}, "tinker_bench", 3, 10.0, "crafting")
S("boiler", "b:boiler", {"steel_ingot": 6, "pipe_section": 4}, "tinker_bench", 3, 20.0, "crafting")
S("gear_block", "b:gear_block", {"gear": 4}, "tinker_bench", 2, 6.0, "crafting")
S("smartphone", "smartphone", {"wire": 6, "b:glass": 1, "clockwork": 1, "gem_quartz": 2}, "tinker_bench", 3, 40.0, "crafting")
S("lockpick", "lockpick", {"iron_nugget": 2}, "tinker_bench", 1, 3.0, "crafting", n=2)
S("brass_knuckles", "brass_knuckles", {"brass_ingot": 1}, "tinker_bench", 2, 5.0, "crafting")
# firearms (technology makes these possible; no fixed ages - the gunsmith station tier decides)
S("lead_shot", "lead_shot", {"iron_nugget": 1, "gunpowder": 1}, "gunsmith_bench", 1, 3.0, "smithing", n=6)
S("flintlock_pistol", "flintlock_pistol", {"iron_ingot": 2, "b:planks_dark": 1, "flint": 1, "spring": 1}, "gunsmith_bench", 1, 16.0, "smithing")
S("musket", "musket", {"iron_ingot": 4, "b:planks_dark": 2, "flint": 1, "spring": 1}, "gunsmith_bench", 1, 20.0, "smithing")
S("cartridge", "cartridge", {"brass_ingot": 1, "gunpowder": 1, "iron_nugget": 1}, "gunsmith_bench", 2, 4.0, "smithing", n=8)
S("revolver", "revolver", {"steel_ingot": 3, "spring": 2, "b:planks_dark": 1}, "gunsmith_bench", 2, 24.0, "smithing")
S("rifle", "rifle", {"steel_ingot": 5, "spring": 2, "b:planks_dark": 2, "lens": 1}, "gunsmith_bench", 3, 30.0, "smithing")
S("shotgun", "shotgun", {"steel_ingot": 4, "spring": 1, "b:planks_dark": 2}, "gunsmith_bench", 2, 24.0, "smithing")
S("shell", "shell", {"brass_ingot": 1, "gunpowder": 1, "iron_nugget": 2}, "gunsmith_bench", 2, 4.0, "smithing", n=6)
# jewellery
S("ring_gold", "ring_gold", {"gold_ingot": 1}, "jeweler_bench", 1, 8.0, "crafting", n=2)
S("ring_silver", "ring_silver", {"silver_ingot": 1}, "jeweler_bench", 1, 8.0, "crafting", n=2)
S("engagement_ring", "engagement_ring", {"gold_ingot": 1, "gem_diamond": 1}, "jeweler_bench", 2, 14.0, "crafting")
S("necklace", "necklace", {"gold_ingot": 1, "gem_ruby": 1}, "jeweler_bench", 2, 12.0, "crafting")
S("pendant", "pendant", {"silver_ingot": 1}, "jeweler_bench", 1, 8.0, "crafting")
S("gold_block", "b:gold_block", {"gold_ingot": 9}, "jeweler_bench", 1, 6.0, "crafting")
S("cut_quartz", "gem_quartz", {"b:crystal": 1}, "jeweler_bench", 1, 4.0, "crafting", n=2)
# papermaking, parchment, printing and bookbinding
S("paper", "paper", {"pulp": 2}, "printing_press", 1, 3.0, "crafting", n=3)
S("parchment", "parchment", {"hide": 1, "lime": 1}, "scribe_desk", 1, 5.0, "crafting", n=3)
S("ink", "ink", {"charcoal": 1, "water_flask": 1}, "scribe_desk", 1, 2.0, "crafting", n=3)
S("quill", "quill", {"feather": 1}, "scribe_desk", 1, 1.0, "crafting")
S("book_blank", "book_blank", {"paper": 4, "leather": 1, "thread": 1}, "printing_press", 1, 6.0, "crafting")
S("book_bound_parchment", "book_blank", {"parchment": 4, "leather": 1, "thread": 1}, "scribe_desk", 1, 8.0, "crafting")
S("write_book", "book", {"book_blank": 1, "ink": 1}, "scribe_desk", 1, 20.0, "speech", tags=["writes"])
S("print_book", "book", {"book_blank": 1, "ink": 1}, "printing_press", 2, 8.0, "crafting", tags=["writes"])
S("newspaper", "newspaper", {"paper": 1, "ink": 1}, "printing_press", 2, 4.0, "crafting", n=4, tags=["writes"])
S("map", "map_scroll", {"parchment": 1, "ink": 1, "compass": 0}, "scribe_desk", 2, 12.0, "speech")
S("library_copy", "book", {"book_blank": 1, "ink": 1}, "library_desk", 1, 24.0, "speech", tags=["writes"])
S("forged_papers", "forged_papers", {"parchment": 1, "ink": 1}, "scribe_desk", 2, 10.0, "speech", tags=["crime"])
# sewing and clothing (garments are generated per order)
S("sew_garment", "cloth:tunic", {"cloth_linen": 2, "thread": 1}, "sewing_table", 1, 10.0, "crafting", tags=["garment"])
S("sew_garment_wool", "cloth:sweater", {"cloth_wool": 2, "thread": 1}, "sewing_table", 1, 12.0, "crafting", tags=["garment"])
S("sew_dress", "cloth:sundress", {"cloth_cotton": 3, "thread": 1}, "sewing_table", 2, 14.0, "crafting", tags=["garment"])
S("sew_suit", "cloth:suit_jacket", {"cloth_wool": 3, "cloth_silk": 1, "thread": 2}, "sewing_table", 3, 24.0, "crafting", tags=["garment"])
S("sew_gown", "cloth:gown", {"cloth_silk": 4, "thread": 2}, "sewing_table", 3, 26.0, "crafting", tags=["garment"])
S("sew_jeans", "cloth:jeans", {"cloth_denim": 2, "thread": 1}, "sewing_table", 2, 12.0, "crafting", tags=["garment"])
S("sew_boots", "cloth:work_boots", {"leather": 2, "thread": 1}, "sewing_table", 1, 12.0, "crafting", tags=["garment"])
S("rack_garment", "cloth:blouse", {"cloth_silk": 1, "thread": 1}, "clothing_rack", 2, 10.0, "trade", tags=["garment"])
S("chainmail", "cloth:chainmail", {"iron_ingot": 6, "nails": 6}, "armor_stand", 2, 24.0, "smithing", tags=["garment"])
S("helmet", "cloth:helmet", {"iron_ingot": 3, "leather": 1}, "armor_stand", 1, 12.0, "smithing", tags=["garment"])
# farming, florists, animals
S("seed_flower_breed", "seed_flower", {"flower_item": 2}, "florist_bench", 1, 6.0, "farming", n=2, tags=["breed"])
S("bouquet_station", "bouquet", {"flower_item": 3, "rope": 0}, "florist_bench", 1, 3.0, "farming")
S("seeds_wheat", "seed_wheat", {"wheat": 1}, "farm_station", 1, 1.0, "farming", n=2)
S("seeds_potato", "seed_potato", {"potato": 1}, "farm_station", 1, 1.0, "farming", n=2)
S("seeds_carrot", "seed_carrot", {"carrot": 1}, "farm_station", 1, 1.0, "farming", n=2)
S("hay_bale", "b:hay_bale", {"wheat": 9}, "farm_station", 1, 3.0, "farming")
S("wool_shear", "wool", {"animal_feed": 1}, "shepherd_post", 1, 6.0, "animal_handling", n=2)
S("milk_farm", "milk", {"animal_feed": 1, "bucket": 0}, "shepherd_post", 1, 6.0, "animal_handling", n=2)
S("eggs", "egg", {"animal_feed": 1}, "farm_station", 1, 4.0, "animal_handling", n=3)
S("train_animal", "leash", {"animal_feed": 2, "rope": 1}, "trainer_post", 1, 10.0, "animal_handling")
S("butcher_hide", "hide", {"raw_beef": 0, "animal_feed": 2}, "hunter_rack", 1, 6.0, "animal_handling")
S("venison", "raw_venison", {"arrow": 1}, "hunter_rack", 1, 8.0, "bow", n=2)
S("chop_logs", "b:log_oak", {"stick": 0}, "chopping_block", 1, 6.0, "woodcutting", n=2)
S("firewood", "charcoal", {"b:log_pine": 1}, "chopping_block", 1, 3.0, "woodcutting", n=2)
S("mine_coal", "coal", {"stick": 0}, "mine_cart", 1, 6.0, "mining", n=2)
S("mine_iron", "raw_iron", {"stick": 0}, "mine_cart", 1, 8.0, "mining")
S("mine_copper", "raw_copper", {"stick": 0}, "mine_cart", 1, 8.0, "mining")
S("mine_gems", "gem_quartz", {"stick": 0}, "mine_cart", 2, 12.0, "mining")
S("catch_fish", "raw_trout", {"bait": 1}, "fishing_dock", 1, 8.0, "fishing")
S("catch_cod", "raw_cod", {"bait": 1}, "fishing_dock", 1, 8.0, "fishing")
S("catch_salmon", "raw_salmon", {"bait": 1}, "fishing_dock", 2, 10.0, "fishing")
S("bait", "bait", {"b:dirt": 1}, "fishing_dock", 1, 2.0, "fishing", n=4)
S("builder_planks", "b:planks_oak", {"b:log_oak": 1}, "builder_table", 1, 1.0, "building", n=4)
S("builder_bricks", "b:bricks", {"brick": 4}, "builder_table", 1, 2.0, "building")
S("builder_plaster", "b:plaster_cream", {"plaster_mix": 1, "dye_yellow": 0}, "builder_table", 1, 2.0, "building", n=2)
S("haircut", "note", {"stick": 0}, "barber_chair", 1, 8.0, "crafting", tags=["service"])
S("music_piece", "note", {"paper": 1}, "music_stand", 1, 12.0, "music", tags=["writes"])
S("lesson_notes", "note", {"paper": 1, "ink": 0}, "school_desk", 1, 6.0, "speech", tags=["writes"])
S("sermon", "note", {"paper": 1}, "holy_altar", 1, 8.0, "speech", tags=["writes"])
S("treat_wounds", "bandage", {"cloth_linen": 1}, "medical_station", 1, 4.0, "medicine", n=2)
S("deed_paper", "deed", {"parchment": 1, "ink": 1}, "realtor_desk", 1, 6.0, "speech")
S("noble_decree", "letter", {"parchment": 1, "ink": 1}, "noble_desk", 1, 6.0, "speech", tags=["writes"])
S("stock_cert", "stock_certificate", {"paper": 1}, "exchange_terminal", 1, 2.0, "trade")
S("contract", "letter", {"paper": 1, "ink": 1}, "ceo_desk", 1, 6.0, "trade", tags=["writes"])
S("bank_note", "letter", {"paper": 1}, "teller_counter", 1, 3.0, "trade")
S("pawn_appraise", "note", {"paper": 0}, "pawn_counter", 1, 3.0, "trade", tags=["service"])
S("general_goods", "rope", {"flax_fiber": 3}, "general_counter", 1, 4.0, "trade")
S("grocer_pack", "apple", {"seed_wheat": 0}, "grocer_stall", 1, 3.0, "trade", n=0)
S("guard_report", "note", {"paper": 0}, "guard_post", 1, 6.0, "speech", tags=["service"])
S("armor_repair", "nails", {"iron_ingot": 1}, "armor_stand", 1, 4.0, "smithing", n=6)
# generation 2: the café, noodle bar, konbini, arcade, museum and explorers' lodge
S("espresso", "espresso", {"coffee_beans": 1, "water_flask": 1}, "espresso_machine", 1, 2.0, "cooking", n=2)
S("latte", "latte", {"coffee_beans": 1, "milk": 1}, "espresso_machine", 1, 3.0, "cooking", n=2)
S("hot_cocoa", "hot_cocoa", {"milk": 1, "sugar": 1}, "espresso_machine", 1, 3.0, "cooking", n=2)
S("croissant", "croissant", {"flour": 1, "butter": 1}, "espresso_machine", 2, 4.0, "cooking", n=2)
S("muffin", "muffin", {"flour": 1, "berries": 1, "sugar": 1}, "espresso_machine", 2, 4.0, "cooking", n=2)
S("cafe_coffee", "coffee", {"coffee_beans": 1, "water_flask": 1}, "espresso_machine", 1, 2.0, "cooking", n=3)
S("ramen", "ramen", {"flour": 1, "cooked_pork": 1, "egg": 1}, "noodle_counter", 1, 5.0, "cooking", n=2)
S("ramen_veg", "ramen", {"flour": 1, "cabbage": 1}, "noodle_counter", 1, 5.0, "cooking", n=2)
S("onigiri", "onigiri", {"wheat": 1, "raw_trout": 0}, "noodle_counter", 1, 2.0, "cooking", n=2)
S("konbini_noodles", "instant_noodles", {"flour": 1, "salt": 0}, "konbini_counter", 1, 2.0, "trade", n=3)
S("konbini_tea", "bottled_tea", {"water_flask": 1}, "konbini_counter", 1, 1.5, "trade", n=2)
S("konbini_onigiri", "onigiri", {"wheat": 1}, "konbini_counter", 1, 2.0, "trade", n=2)
S("konbini_beans", "canned_beans", {"potato": 0}, "konbini_counter", 1, 2.0, "trade", n=2)
S("arcade_tokens", "arcade_token", {"copper_ingot": 1}, "arcade_cabinet", 1, 3.0, "trade", n=10)
S("museum_ticket", "museum_ticket", {"paper": 1}, "curator_desk", 1, 2.0, "speech", n=4)
S("study_relic", "glyph_tablet", {"ancient_relic": 1}, "curator_desk", 2, 20.0, "speech", tags=["writes"])
S("chart_map", "map_scroll", {"paper": 1, "ink": 1}, "cartographer_table", 1, 10.0, "speech")
S("field_journal", "field_journal", {"paper": 2, "leather": 1}, "cartographer_table", 1, 6.0, "crafting")
S("expedition_pack", "expedition_pack", {"cloth_canvas": 2, "rope": 1, "leather": 1}, "cartographer_table", 1, 8.0, "crafting")
S("bedroll", "b:bedroll", {"cloth_canvas": 2, "wool": 1}, "cartographer_table", 1, 6.0, "crafting")
S("compass_lodge", "compass", {"iron_ingot": 1, "b:glass": 1}, "cartographer_table", 2, 8.0, "crafting")

# station upgrades: refine materials, then upgrade the profession block to unlock better recipes
UPGRADES = {}
for st in B.STATIONS:
    UPGRADES[(st, 2)] = {"iron_ingot": 6, "b:planks_dark": 4, "nails": 8}
    UPGRADES[(st, 3)] = {"steel_ingot": 6, "brass_ingot": 4, "gear": 4}
UPGRADES[("smithing_anvil", 2)] = {"iron_ingot": 10, "b:stone_bricks": 4}
UPGRADES[("smithing_anvil", 3)] = {"steel_ingot": 12, "b:iron_block": 1}
UPGRADES[("gunsmith_bench", 2)] = {"steel_ingot": 8, "spring": 4}
UPGRADES[("gunsmith_bench", 3)] = {"steel_ingot": 12, "clockwork": 1, "lens": 2}
UPGRADES[("kiln", 2)] = {"brick": 16, "iron_ingot": 4}
UPGRADES[("kiln", 3)] = {"brick": 24, "steel_ingot": 6}


def for_station(station, tier=3):
    return [r for r in RECIPES if r["station"] == station and r["tier"] <= tier]


def hand_recipes():
    return [r for r in RECIPES if r["station"] is None]


def can_make(r, counts):
    for k, n in r["in"].items():
        if n > 0 and counts.get(k, 0) < n:
            return False
    return True


def missing(r, counts):
    return {k: n - counts.get(k, 0) for k, n in r["in"].items() if n > 0 and counts.get(k, 0) < n}


def outputs_of_station(station):
    return sorted({r["out"] for r in RECIPES if r["station"] == station and r["n"] > 0})


def client_recipes():
    return [{"id": r["id"], "out": r["out"], "n": r["n"], "in": {k: v for k, v in r["in"].items() if v > 0},
             "tools": [k for k, v in r["in"].items() if v == 0], "station": r["station"], "tier": r["tier"], "time": r["time"],
             "skill": r["skill"]} for r in RECIPES]


def validate():
    """Every input/output must be a known item or a garment template."""
    from .clothing import CLOTHES
    bad = []
    for r in RECIPES:
        for k in list(r["in"].keys()) + [r["out"]]:
            if k.startswith("cloth:"):
                if k.split(":", 1)[1] not in CLOTHES:
                    bad.append((r["id"], k))
            elif I.get(k) is None:
                bad.append((r["id"], k))
    return bad
