"""Block registry shared by the server simulation and the browser client.

Every block has a numeric id (uint16 in chunk storage) plus a per-block meta
byte whose meaning depends on the block shape:

  stairs  : bits0-1 facing (0=N,1=E,2=S,3=W, the side the stairs ascend to),
            bit2 upside-down
  door    : bits0-1 facing, bit2 open, bit3 hinge-right, bit4 upper half,
            bit5 locked (crouch + use; on both halves - see DOOR_LOCKED)
  bed     : bits0-1 facing (towards head), bit2 head part
  slab    : bit0 top half
  log     : bits0-1 axis (0=y,1=x,2=z)
  pipe    : bits0-1 axis
  liquid  : bits0-2 level (0 = source, 1..7 flowing distance), bit3 falling
  layer   : bits0-2 snow layers-1 (0..7)
  crop    : bits0-2 growth stage
  chair/station/furniture : bits0-1 = direction the front faces (a chair: the
            direction the sitter looks)
  ladder/torch/sign/banner/painting : bits0-1 = direction the object faces,
            i.e. away from the wall that supports it (a sign: bit2 standing
            on a post, bit3 hanging from the block above - both lettered on
            both sides; web/js/shapes.js signParts)
  gate/floodgate : bit2 open, bit0 axis for gates
  carpet/wool/neon : colour is in the block id itself
  plate   : (the NPC Display Stand) no meta; its settings live in its tile (sim/display.py)

Collision shapes are expressed in local block space [0,1]^3 and must match the
client implementation in web/js/blockshapes.js exactly.
"""

BLOCKS = []
BY_NAME = {}

N, E, S, W = 0, 1, 2, 3
DIRS = [(0, -1), (1, 0), (0, 1), (-1, 0)]  # dx, dz per facing
DOOR_LOCKED = 32                             # door meta bit: locked shut (nobody without the key gets through)


def _add(name, label, **kw):
    bid = len(BLOCKS)
    d = {
        "id": bid,
        "name": name,
        "label": label,
        "shape": "cube",
        "solid": True,        # has collision
        "opaque": True,       # hides neighbour faces / blocks light
        "pass": "opaque",     # render pass: opaque | cutout | blend | none
        "tex": None,
        "hardness": 1.0,
        "tool": None,
        "drops": None,
        "light": 0,
        "tint": None,
        "mat": "stone",
        "color": (128, 128, 128),
        "tags": [],
        "flammable": False,
        "value": 1,
        "climb": False,
        "station": None,
        "replaceable": False,
        "falls": False,
        "damage": 0,
        "container": 0,
        "furniture": None,
    }
    d.update(kw)
    if d["tex"] is None:
        d["tex"] = {"all": name}
    if isinstance(d["tex"], str):
        d["tex"] = {"all": d["tex"]}
    if d["shape"] not in ("cube", "station", "counter_cube"):
        if "opaque" not in kw:
            d["opaque"] = False
    BLOCKS.append(d)
    BY_NAME[name] = d
    return bid


def cube(name, label, tex=None, **kw):
    return _add(name, label, tex=tex, **kw)


# --------------------------------------------------------------------------
# Natural blocks
AIR = _add("air", "Air", shape="none", solid=False, opaque=False, **{"pass": "none"}, hardness=0,
           mat="air", color=(0, 0, 0), replaceable=True)
BEDROCK = cube("bedrock", "Bedrock", hardness=-1, color=(40, 40, 44), tags=["natural"])
STONE = cube("stone", "Stone", hardness=1.5, tool="pickaxe", drops="cobblestone", color=(122, 122, 125), tags=["natural", "stone"])
DEEPSLATE = cube("deepslate", "Deepslate", hardness=3.0, tool="pickaxe", color=(72, 72, 78), tags=["natural", "stone"])
COBBLE = cube("cobblestone", "Cobblestone", hardness=2.0, tool="pickaxe", color=(110, 110, 110), tags=["stone", "build", "poor"])
MOSSY_COBBLE = cube("mossy_cobblestone", "Mossy Cobblestone", hardness=2.0, tool="pickaxe", color=(96, 118, 90), tags=["stone", "build", "old"])
DIRT = cube("dirt", "Dirt", hardness=0.5, tool="shovel", mat="dirt", color=(121, 85, 58), tags=["natural", "soil"])
GRASS = cube("grass", "Grass Block", tex={"top": "grass_top", "bottom": "dirt", "side": "grass_side"},
             hardness=0.6, tool="shovel", drops="dirt", mat="grass", tint="grass", color=(92, 150, 62), tags=["natural", "soil"])
COARSE_DIRT = cube("coarse_dirt", "Coarse Dirt", hardness=0.5, tool="shovel", mat="dirt", color=(110, 80, 56), tags=["natural", "soil"])
PODZOL = cube("podzol", "Podzol", tex={"top": "podzol_top", "bottom": "dirt", "side": "podzol_side"}, hardness=0.5, tool="shovel",
              drops="dirt", mat="dirt", color=(98, 70, 40), tags=["natural", "soil"])
SAND = cube("sand", "Sand", hardness=0.5, tool="shovel", mat="sand", color=(219, 207, 160), falls=True, tags=["natural"])
RED_SAND = cube("red_sand", "Red Sand", hardness=0.5, tool="shovel", mat="sand", color=(190, 102, 33), falls=True, tags=["natural"])
SANDSTONE = cube("sandstone", "Sandstone", tex={"top": "sandstone_top", "bottom": "sandstone_top", "side": "sandstone_side"},
                 hardness=0.8, tool="pickaxe", color=(216, 200, 150), tags=["natural", "stone", "build"])
GRAVEL = cube("gravel", "Gravel", hardness=0.6, tool="shovel", mat="gravel", color=(130, 124, 122), falls=True, tags=["natural", "road"])
CLAY = cube("clay", "Clay", hardness=0.6, tool="shovel", mat="dirt", color=(160, 166, 178), tags=["natural"])
SNOW_BLOCK = cube("snow_block", "Snow Block", hardness=0.2, tool="shovel", mat="snow", color=(240, 246, 250), tags=["natural", "cold"])
ICE = cube("ice", "Ice", hardness=0.5, tool="pickaxe", mat="glass", color=(150, 190, 245), opaque=False, **{"pass": "blend"}, tags=["natural", "cold"])
PACKED_ICE = cube("packed_ice", "Packed Ice", hardness=0.5, tool="pickaxe", mat="glass", color=(140, 180, 240), tags=["natural", "cold"])
SNOW_LAYER = _add("snow_layer", "Snow", shape="layer", solid=True, **{"pass": "opaque"}, tex="snow_block", hardness=0.1,
                  tool="shovel", mat="snow", color=(244, 248, 252), replaceable=True, drops="snowball", tags=["natural", "cold"])
WATER = _add("water", "Water", shape="liquid", solid=False, **{"pass": "blend"}, tex="water", hardness=-1, mat="water",
             color=(48, 92, 200), tint="water", replaceable=True, tags=["natural", "liquid"])
LAVA = _add("lava", "Lava", shape="liquid", solid=False, **{"pass": "opaque"}, tex="lava", hardness=-1, mat="lava",
            color=(220, 90, 20), light=15, replaceable=True, damage=8, tags=["natural", "liquid", "danger"])
OBSIDIAN = cube("obsidian", "Obsidian", hardness=25, tool="pickaxe", color=(28, 20, 40), tags=["natural", "stone", "luxury"])
ASH = cube("ash", "Ash", hardness=0.4, tool="shovel", mat="sand", color=(92, 90, 88), tags=["natural", "blight"])
SCRAP = cube("scrap_heap", "Scrap Heap", hardness=1.5, tool="pickaxe", mat="metal", color=(118, 74, 48), drops="scrap_metal",
             tags=["natural", "blight", "metal"])
SLAG = cube("slag", "Slag", hardness=1.5, tool="pickaxe", color=(58, 50, 46), tags=["natural", "blight"])
MUD = cube("mud", "Mud", hardness=0.5, tool="shovel", mat="dirt", color=(64, 54, 50), tags=["natural", "soil"])
PEAT = cube("peat", "Peat", hardness=0.5, tool="shovel", mat="dirt", color=(56, 42, 30), tags=["natural", "fuel"])
BASALT = cube("basalt", "Basalt", tex={"top": "basalt_top", "bottom": "basalt_top", "side": "basalt_side"}, hardness=1.3,
              tool="pickaxe", color=(78, 78, 84), tags=["natural", "stone"])
GRANITE = cube("granite", "Granite", hardness=1.5, tool="pickaxe", color=(150, 104, 86), tags=["natural", "stone", "build"])
MARBLE = cube("marble", "Marble", hardness=1.5, tool="pickaxe", color=(232, 230, 226), tags=["natural", "stone", "build", "luxury"])
LIMESTONE = cube("limestone", "Limestone", hardness=1.2, tool="pickaxe", color=(206, 198, 176), tags=["natural", "stone", "build"])
COAL_ORE = cube("coal_ore", "Coal Ore", tex="ore:#1d1d1d", hardness=3, tool="pickaxe", drops="coal", color=(100, 100, 100), tags=["ore"])
IRON_ORE = cube("iron_ore", "Iron Ore", tex="ore:#d8a27a", hardness=3, tool="pickaxe", drops="raw_iron", color=(136, 120, 112), tags=["ore"])
COPPER_ORE = cube("copper_ore", "Copper Ore", tex="ore:#c8663a", hardness=3, tool="pickaxe", drops="raw_copper", color=(130, 110, 100), tags=["ore"])
TIN_ORE = cube("tin_ore", "Tin Ore", tex="ore:#c4ccd0", hardness=3, tool="pickaxe", drops="raw_tin", color=(130, 130, 134), tags=["ore"])
GOLD_ORE = cube("gold_ore", "Gold Ore", tex="ore:#f4d03a", hardness=3, tool="pickaxe", drops="raw_gold", color=(140, 130, 100), tags=["ore"])
SILVER_ORE = cube("silver_ore", "Silver Ore", tex="ore:#e8eef2", hardness=3, tool="pickaxe", drops="raw_silver", color=(140, 140, 146), tags=["ore"])
GEM_ORE = cube("gem_ore", "Gem Ore", tex="ore:#3ae07a", hardness=4, tool="pickaxe", drops="raw_gem", color=(110, 140, 120), tags=["ore"])
SALTPETER_ORE = cube("saltpeter_ore", "Saltpeter Ore", tex="ore:#f2f2e6", hardness=2.5, tool="pickaxe", drops="saltpeter", color=(150, 148, 140), tags=["ore"])
SULFUR_ORE = cube("sulfur_ore", "Sulfur Ore", tex="ore:#e6e23a", hardness=2.5, tool="pickaxe", drops="sulfur", color=(150, 146, 100), tags=["ore"])
CRYSTAL = cube("crystal", "Glow Crystal", hardness=1.0, tool="pickaxe", mat="glass", light=10, color=(150, 120, 230), opaque=False,
               **{"pass": "cutout"}, drops="crystal_shard", tags=["natural", "luxury"])
FARMLAND = _add("farmland", "Farmland", shape="farmland", opaque=False, tex={"top": "farmland_top", "bottom": "dirt", "side": "dirt"},
                hardness=0.6, tool="shovel", drops="dirt", mat="dirt", color=(92, 60, 38), tags=["soil", "farm"])
PATH = _add("path", "Dirt Path", shape="farmland", opaque=False, tex={"top": "path_top", "bottom": "dirt", "side": "path_side"},
            hardness=0.6, tool="shovel", drops="dirt", mat="dirt", color=(148, 122, 72), tags=["road"])
DRY_GRASS = cube("dry_grass", "Dry Grass", tex={"top": "dry_grass_top", "bottom": "dirt", "side": "dry_grass_side"}, hardness=0.6,
                 tool="shovel", drops="dirt", mat="grass", color=(170, 160, 90), tags=["natural", "soil"])
CRACKED_EARTH = cube("cracked_earth", "Cracked Earth", hardness=0.8, tool="shovel", mat="dirt", color=(120, 96, 76), tags=["natural", "blight"])
MOSS = cube("moss_block", "Moss", hardness=0.3, tool="hoe", mat="grass", color=(84, 110, 50), tags=["natural"])
MYCELIUM = cube("mycelium", "Mycelium", tex={"top": "mycelium_top", "bottom": "dirt", "side": "mycelium_side"}, hardness=0.6,
                tool="shovel", drops="dirt", mat="grass", color=(110, 96, 110), tags=["natural"])
TERRACOTTA = cube("terracotta", "Terracotta", tex="terracotta:#a05a3c", hardness=1.25, tool="pickaxe", color=(160, 90, 60), tags=["build"])
BONE_BLOCK = cube("bone_block", "Fossil Bone", tex={"top": "bone_top", "bottom": "bone_top", "side": "bone_side"}, hardness=2,
                  tool="pickaxe", drops="bone", color=(226, 222, 200), tags=["natural"])

# --------------------------------------------------------------------------
# Wood & plants
WOODS = ["oak", "birch", "pine", "jungle", "acacia", "dark", "dead"]
WOOD_COLORS = {"oak": (160, 130, 80), "birch": (200, 186, 130), "pine": (110, 80, 50), "jungle": (160, 112, 76),
               "acacia": (170, 92, 50), "dark": (70, 46, 26), "dead": (110, 100, 90)}
LOG = {}
for _w in WOODS:
    LOG[_w] = _add("log_" + _w, _w.capitalize() + " Log", tex={"top": "log_top:" + _w, "bottom": "log_top:" + _w, "side": "log_side:" + _w},
                   hardness=2.0, tool="axe", mat="wood", color=WOOD_COLORS[_w], flammable=True, tags=["wood", "log", "natural"])
LEAVES = {}
for _w in ["oak", "birch", "pine", "jungle", "acacia", "dark", "blossom", "autumn"]:
    LEAVES[_w] = _add("leaves_" + _w, _w.capitalize() + " Leaves", shape="cube", solid=True, opaque=False, **{"pass": "cutout"},
                      tex="leaves:" + _w, hardness=0.2, tool="shears", mat="leaves", tint=None if _w in ("blossom", "autumn") else "foliage",
                      color=(60, 110, 40) if _w != "blossom" else (240, 170, 200), flammable=True, drops="leaf_litter",
                      tags=["leaves", "natural", "foliage"])
PLANKS = {}
for _w in ["oak", "birch", "pine", "jungle", "acacia", "dark"]:
    PLANKS[_w] = cube("planks_" + _w, _w.capitalize() + " Planks", tex="planks:" + _w, hardness=2.0, tool="axe", mat="wood",
                      color=WOOD_COLORS[_w], flammable=True, tags=["wood", "build"])

TALL_GRASS = _add("tall_grass", "Tall Grass", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
                  tint="grass", color=(90, 140, 60), replaceable=True, drops="seeds_grass", tags=["plant", "foliage", "cover"])
FERN = _add("fern", "Fern", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant", tint="grass",
            color=(80, 130, 60), replaceable=True, drops=None, tags=["plant", "foliage", "cover"])
DEAD_BUSH = _add("dead_bush", "Dead Bush", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
                 color=(130, 100, 60), replaceable=True, drops="stick", tags=["plant"])
CACTUS = _add("cactus", "Cactus", shape="cactus", **{"pass": "cutout"}, tex={"top": "cactus_top", "bottom": "cactus_top", "side": "cactus_side"},
              hardness=0.4, mat="plant", color=(60, 130, 50), damage=1, tags=["plant"])
FLOWER = _add("flower", "Flower", shape="cross", solid=False, **{"pass": "cutout"}, tex="flower", hardness=0, mat="plant",
              color=(220, 80, 120), replaceable=True, drops="flower", tags=["plant", "flower", "genome", "beauty"])
MUSHROOM_RED = _add("mushroom_red", "Red Mushroom", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
                    color=(200, 40, 40), drops="mushroom_red", tags=["plant", "food"])
MUSHROOM_BROWN = _add("mushroom_brown", "Brown Mushroom", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0,
                      mat="plant", color=(150, 110, 80), drops="mushroom_brown", tags=["plant", "food"])
GLOW_MUSHROOM = _add("glow_mushroom", "Glow Mushroom", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0,
                     mat="plant", light=9, color=(80, 220, 220), drops="glow_mushroom", tags=["plant"])
SUGARCANE = _add("sugarcane", "Sugarcane", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
                 tint="grass", color=(120, 180, 90), drops="sugarcane", tags=["plant", "crop"])
REEDS = _add("reeds", "Reeds", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant", color=(120, 140, 70),
             replaceable=True, drops="reed", tags=["plant", "cover"])
LILY_PAD = _add("lily_pad", "Lily Pad", shape="lily", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
                color=(40, 120, 40), drops="lily_pad", tags=["plant"])
VINE = _add("vine", "Vine", shape="vine", solid=False, **{"pass": "cutout"}, hardness=0.2, mat="plant", tint="foliage",
            color=(60, 110, 40), climb=True, replaceable=True, drops="vine", tags=["plant"])
SAPLING = _add("sapling", "Sapling", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0, mat="plant",
               color=(70, 140, 50), drops="sapling", tags=["plant", "genome"])
BERRY_BUSH = _add("berry_bush", "Berry Bush", shape="cross", solid=False, **{"pass": "cutout"}, hardness=0.2, mat="plant",
                  color=(60, 100, 50), drops="berries", tags=["plant", "food", "cover"])
CROPS = {}
for _c, _col in [("wheat", (210, 190, 90)), ("carrot", (230, 120, 40)), ("potato", (190, 160, 90)), ("flax", (110, 140, 220)),
                 ("cabbage", (110, 180, 80)), ("grape", (100, 50, 120)), ("hops", (130, 190, 80)), ("cotton", (240, 240, 240)),
                 ("barley", (200, 180, 100)), ("tomato", (220, 50, 40)), ("coffee", (110, 60, 40)), ("tobacco", (140, 150, 70))]:
    CROPS[_c] = _add("crop_" + _c, _c.capitalize() + " Crop", shape="crop", solid=False, **{"pass": "cutout"}, tex="crop:" + _c,
                     hardness=0, mat="plant", color=_col, drops=_c, tags=["plant", "crop", "genome"])
PUMPKIN = cube("pumpkin", "Pumpkin", tex={"top": "pumpkin_top", "bottom": "pumpkin_top", "side": "pumpkin_side"}, hardness=1,
               tool="axe", mat="plant", color=(220, 130, 30), drops="pumpkin", tags=["plant", "food"])
MELON = cube("melon", "Melon", tex={"top": "melon_top", "bottom": "melon_top", "side": "melon_side"}, hardness=1, tool="axe",
             mat="plant", color=(110, 160, 40), drops="melon_slice", tags=["plant", "food"])
HAY = cube("hay_bale", "Hay Bale", tex={"top": "hay_top", "bottom": "hay_top", "side": "hay_side"}, hardness=0.5, mat="plant",
           color=(200, 170, 60), flammable=True, tags=["farm"])
BEEHIVE = cube("beehive", "Beehive", tex={"top": "beehive_top", "bottom": "beehive_top", "side": "beehive_side", "front": "beehive_front"},
               hardness=0.6, tool="axe", mat="wood", color=(200, 160, 80), tags=["farm", "bees"])

# --------------------------------------------------------------------------
# Construction materials
STONE_BRICKS = cube("stone_bricks", "Stone Bricks", hardness=1.5, tool="pickaxe", color=(120, 120, 122), tags=["stone", "build", "mid"])
MOSSY_STONE_BRICKS = cube("mossy_stone_bricks", "Mossy Stone Bricks", hardness=1.5, tool="pickaxe", color=(105, 120, 95), tags=["stone", "build", "old"])
CRACKED_STONE_BRICKS = cube("cracked_stone_bricks", "Cracked Stone Bricks", hardness=1.5, tool="pickaxe", color=(110, 110, 110), tags=["stone", "build", "poor", "old"])
BRICKS = cube("bricks", "Bricks", hardness=2.0, tool="pickaxe", color=(150, 80, 66), tags=["build", "mid"])
DIRTY_BRICKS = cube("dirty_bricks", "Sooty Bricks", hardness=2.0, tool="pickaxe", color=(90, 60, 54), tags=["build", "poor", "industrial"])
PLASTER = {}
for _p, _col in [("white", (232, 228, 218)), ("cream", (226, 208, 170)), ("ochre", (204, 160, 90)), ("rose", (210, 160, 150)),
                 ("sky", (170, 196, 214)), ("sage", (170, 190, 150)), ("dirty", (170, 160, 140))]:
    PLASTER[_p] = cube("plaster_" + _p, _p.capitalize() + " Plaster", tex="plaster:" + _p, hardness=1.0, tool="pickaxe",
                       color=_col, tags=["build", "plaster"] + (["poor"] if _p == "dirty" else ["mid"]))
TIMBER = cube("timber_frame", "Timber Frame", hardness=1.5, tool="axe", mat="wood", color=(200, 190, 170), tags=["build", "rustic"])
TIMBER_X = cube("timber_cross", "Timber Cross Frame", hardness=1.5, tool="axe", mat="wood", color=(190, 180, 160), tags=["build", "rustic"])
CONCRETE = {}
for _c, _col in [("white", (220, 222, 222)), ("gray", (128, 130, 132)), ("dark", (60, 62, 66)), ("stained", (110, 106, 96)),
                 ("beige", (200, 186, 160)), ("blue", (60, 80, 130)), ("red", (150, 50, 46))]:
    CONCRETE[_c] = cube("concrete_" + _c, _c.capitalize() + " Concrete", tex="concrete:" + _c, hardness=1.8, tool="pickaxe",
                        color=_col, tags=["build", "modern"] + (["poor"] if _c == "stained" else []))
ASPHALT = cube("asphalt", "Asphalt", hardness=1.5, tool="pickaxe", color=(44, 44, 48), tags=["road", "modern"])
ASPHALT_YELLOW = cube("asphalt_line_yellow", "Road Line (Yellow)", tex="asphalt_line:#e8c020", hardness=1.5, tool="pickaxe", color=(60, 58, 40), tags=["road", "modern"])
ASPHALT_WHITE = cube("asphalt_line_white", "Road Line (White)", tex="asphalt_line:#e8e8e8", hardness=1.5, tool="pickaxe", color=(70, 70, 72), tags=["road", "modern"])
SIDEWALK = cube("sidewalk", "Sidewalk", hardness=1.5, tool="pickaxe", color=(170, 170, 168), tags=["road", "modern"])
COBBLE_ROAD = cube("cobble_road", "Cobbled Road", hardness=2.0, tool="pickaxe", color=(120, 116, 110), tags=["road"])
GLASS = cube("glass", "Glass", hardness=0.3, mat="glass", opaque=False, **{"pass": "cutout"}, color=(200, 230, 240), drops=None, tags=["build", "glass"])
GLASS_TINTED = cube("glass_tinted", "Tinted Glass", hardness=0.3, mat="glass", opaque=False, **{"pass": "blend"}, color=(50, 60, 70), drops=None, tags=["build", "glass", "modern"])
GLASS_BLUE = cube("glass_blue", "Office Glass", hardness=0.3, mat="glass", opaque=False, **{"pass": "blend"}, color=(90, 150, 190), drops=None, tags=["build", "glass", "modern"])
WINDOW = cube("window_frame", "Framed Window", hardness=0.5, mat="glass", opaque=False, **{"pass": "cutout"}, color=(190, 210, 220), drops=None, tags=["build", "glass", "rustic"])
STAINED_GLASS = cube("stained_glass", "Stained Glass", hardness=0.3, mat="glass", opaque=False, **{"pass": "blend"}, color=(170, 80, 160), drops=None, tags=["build", "glass", "luxury", "holy"])
IRON_BLOCK = cube("iron_block", "Iron Block", hardness=5, tool="pickaxe", mat="metal", color=(200, 200, 204), tags=["metal", "build"])
RUSTED_IRON = cube("rusted_iron", "Rusted Iron", hardness=4, tool="pickaxe", mat="metal", color=(130, 74, 44), tags=["metal", "build", "poor", "industrial"])
COPPER_BLOCK = cube("copper_block", "Copper Block", hardness=3, tool="pickaxe", mat="metal", color=(190, 110, 70), tags=["metal", "build"])
OXIDIZED_COPPER = cube("oxidized_copper", "Verdigris Copper", hardness=3, tool="pickaxe", mat="metal", color=(80, 160, 130), tags=["metal", "build", "old"])
BRASS_BLOCK = cube("brass_block", "Brass Block", hardness=3, tool="pickaxe", mat="metal", color=(200, 170, 80), tags=["metal", "build", "luxury", "industrial"])
METAL_PLATE = cube("metal_plate", "Riveted Plate", hardness=4, tool="pickaxe", mat="metal", color=(110, 114, 120), tags=["metal", "build", "industrial"])
METAL_GRATE = cube("metal_grate", "Metal Grate", hardness=3, tool="pickaxe", mat="metal", opaque=False, **{"pass": "cutout"}, color=(90, 92, 96), tags=["metal", "industrial"])
STEEL_BEAM = cube("steel_beam", "Steel Beam", tex={"top": "steel_beam_end", "bottom": "steel_beam_end", "side": "steel_beam"}, hardness=5,
                  tool="pickaxe", mat="metal", color=(80, 84, 90), tags=["metal", "build", "industrial", "modern"])
GEAR_BLOCK = cube("gear_block", "Gearwork", hardness=4, tool="pickaxe", mat="metal", color=(150, 120, 70), tags=["metal", "industrial", "mechanical"])
PIPE = _add("pipe", "Pipe", shape="pipe", **{"pass": "opaque"}, tex={"all": "pipe_side", "top": "pipe_end", "bottom": "pipe_end"}, hardness=3,
            tool="pickaxe", mat="metal", color=(120, 90, 60), tags=["metal", "industrial"])
BOILER = cube("boiler", "Boiler", tex={"top": "boiler_top", "bottom": "boiler_top", "side": "boiler_side", "front": "boiler_front"},
              hardness=4, tool="pickaxe", mat="metal", light=6, color=(110, 70, 50), tags=["metal", "industrial", "mechanical"])
SMOKESTACK = cube("smokestack", "Smokestack", hardness=2, tool="pickaxe", color=(100, 60, 50), tags=["build", "industrial"])
THATCH = cube("thatch", "Thatch", hardness=0.5, tool="axe", mat="plant", color=(190, 160, 80), flammable=True, tags=["roof", "rustic", "poor"])
ROOF = {}
for _r, _col in [("red", (160, 60, 46)), ("slate", (64, 70, 82)), ("shingle", (84, 58, 40)), ("tin", (150, 154, 158)),
                 ("green", (70, 130, 100)), ("blue", (50, 76, 120)), ("terracotta", (190, 100, 60))]:
    ROOF[_r] = cube("roof_" + _r, _r.capitalize() + " Roofing", tex="roof:" + _r, hardness=1.5, tool="pickaxe", color=_col, tags=["roof", "build"])
WOOL = {}
WOOL_COLORS = [("white", (234, 236, 236)), ("red", (160, 39, 34)), ("blue", (53, 57, 157)), ("green", (84, 109, 27)),
               ("yellow", (248, 197, 39)), ("black", (20, 21, 25)), ("purple", (121, 42, 172)), ("brown", (114, 71, 40)),
               ("orange", (240, 118, 19)), ("pink", (237, 141, 172)), ("cyan", (21, 137, 145)), ("gray", (62, 68, 71))]
for _c, _col in WOOL_COLORS:
    WOOL[_c] = cube("wool_" + _c, _c.capitalize() + " Wool", tex="wool:" + "#%02x%02x%02x" % _col, hardness=0.8, tool="shears",
                    mat="cloth", color=_col, flammable=True, tags=["cloth", "build", "decor"])
CARPET = {}
for _c, _col in WOOL_COLORS:
    CARPET[_c] = _add("carpet_" + _c, _c.capitalize() + " Carpet", shape="carpet", tex="wool:" + "#%02x%02x%02x" % _col,
                      hardness=0.1, mat="cloth", color=_col, flammable=True, tags=["decor", "cloth", "furniture"])
MARBLE_TILES = cube("marble_tiles", "Marble Tiles", hardness=1.5, tool="pickaxe", color=(226, 224, 220), tags=["floor", "luxury"])
CHECKER = cube("checker_tiles", "Checkered Tiles", hardness=1.5, tool="pickaxe", color=(130, 130, 130), tags=["floor", "mid"])
CERAMIC = cube("ceramic_tiles", "Ceramic Tiles", hardness=1.5, tool="pickaxe", color=(220, 230, 232), tags=["floor", "modern"])
PARQUET = cube("parquet", "Parquet Floor", hardness=2, tool="axe", mat="wood", color=(150, 100, 60), tags=["floor", "luxury", "wood"])
SANDSTONE_BRICKS = cube("sandstone_bricks", "Sandstone Bricks", hardness=1.0, tool="pickaxe", color=(214, 196, 146), tags=["build", "stone"])
ADOBE = cube("adobe", "Adobe", hardness=1.0, tool="pickaxe", mat="dirt", color=(190, 150, 110), tags=["build", "rustic"])
COLUMN = cube("column_marble", "Marble Column", tex={"top": "column_top", "bottom": "column_top", "side": "column_side"},
              hardness=1.5, tool="pickaxe", color=(236, 234, 228), tags=["build", "luxury"])
GOLD_BLOCK = cube("gold_block", "Gold Block", hardness=3, tool="pickaxe", mat="metal", color=(246, 208, 60), tags=["metal", "luxury"])
POLISHED_GRANITE = cube("polished_granite", "Polished Granite", hardness=1.5, tool="pickaxe", color=(160, 110, 90), tags=["build", "luxury"])
TERRAZZO = cube("terrazzo", "Terrazzo", hardness=1.5, tool="pickaxe", color=(210, 206, 200), tags=["floor", "modern"])
NEON = {}
for _c, _col in [("pink", (255, 80, 200)), ("cyan", (60, 240, 255)), ("green", (90, 255, 120)), ("amber", (255, 190, 60))]:
    NEON[_c] = cube("neon_" + _c, _c.capitalize() + " Neon", tex="neon:" + "#%02x%02x%02x" % _col, hardness=0.5, mat="glass",
                    light=11, color=_col, tags=["decor", "modern", "light"])
LAMP_BLOCK = cube("lamp_block", "Lamp", hardness=0.5, mat="glass", light=15, color=(250, 230, 170), tags=["light", "decor"])
TORCH = _add("torch", "Torch", shape="torch", solid=False, **{"pass": "cutout"}, hardness=0, mat="wood", light=13,
             color=(250, 200, 100), tags=["light"])
LANTERN = _add("lantern", "Lantern", shape="lantern", solid=False, **{"pass": "cutout"}, hardness=0.5, mat="metal", light=14,
               color=(240, 190, 100), tags=["light", "decor"])
STREET_LAMP = _add("street_lamp", "Street Lamp", shape="lamp_post", **{"pass": "cutout"}, tex={"all": "lamp_post", "top": "lamp_top"},
                   hardness=2, tool="pickaxe", mat="metal", light=15, color=(60, 60, 60), tags=["light", "road"])
CANDLE = _add("candle", "Candle", shape="candle", solid=False, **{"pass": "cutout"}, hardness=0, mat="cloth", light=7,
              color=(240, 230, 200), tags=["light", "decor"])
BRAZIER = _add("brazier", "Brazier", shape="brazier", **{"pass": "cutout"}, hardness=2, tool="pickaxe", mat="metal", light=14,
               color=(90, 70, 60), damage=2, tags=["light", "decor"])

# Shaped building pieces
SLAB = {}
for _m, _t, _col, _tool, _mat in [("stone", "stone_bricks", (120, 120, 122), "pickaxe", "stone"),
                                  ("cobble", "cobblestone", (110, 110, 110), "pickaxe", "stone"),
                                  ("oak", "planks:oak", (160, 130, 80), "axe", "wood"),
                                  ("dark", "planks:dark", (70, 46, 26), "axe", "wood"),
                                  ("brick", "bricks", (150, 80, 66), "pickaxe", "stone"),
                                  ("concrete", "concrete:gray", (128, 130, 132), "pickaxe", "stone"),
                                  ("sandstone", "sandstone_top", (216, 200, 150), "pickaxe", "stone"),
                                  ("marble", "marble_tiles", (226, 224, 220), "pickaxe", "stone")]:
    SLAB[_m] = _add("slab_" + _m, _m.capitalize() + " Slab", shape="slab", **{"pass": "opaque"}, tex=_t, hardness=1.5,
                    tool=_tool, mat=_mat, color=_col, tags=["build", "slab"])
STAIRS = {}
for _m, _t, _col, _tool, _mat in [("stone", "stone_bricks", (120, 120, 122), "pickaxe", "stone"),
                                  ("cobble", "cobblestone", (110, 110, 110), "pickaxe", "stone"),
                                  ("oak", "planks:oak", (160, 130, 80), "axe", "wood"),
                                  ("dark", "planks:dark", (70, 46, 26), "axe", "wood"),
                                  ("brick", "bricks", (150, 80, 66), "pickaxe", "stone"),
                                  ("concrete", "concrete:gray", (128, 130, 132), "pickaxe", "stone"),
                                  ("sandstone", "sandstone_top", (216, 200, 150), "pickaxe", "stone"),
                                  ("marble", "marble_tiles", (226, 224, 220), "pickaxe", "stone"),
                                  ("red", "roof:red", (160, 60, 46), "pickaxe", "stone"),
                                  ("slate", "roof:slate", (64, 70, 82), "pickaxe", "stone"),
                                  ("shingle", "roof:shingle", (84, 58, 40), "axe", "wood"),
                                  ("thatch", "thatch", (190, 160, 80), "axe", "plant"),
                                  ("tin", "roof:tin", (150, 154, 158), "pickaxe", "metal"),
                                  ("green", "roof:green", (70, 130, 100), "pickaxe", "stone"),
                                  ("blue", "roof:blue", (50, 76, 120), "pickaxe", "stone"),
                                  ("terracotta", "roof:terracotta", (190, 100, 60), "pickaxe", "stone")]:
    STAIRS[_m] = _add("stairs_" + _m, _m.capitalize() + " Stairs", shape="stairs", **{"pass": "opaque"}, tex=_t, hardness=1.5,
                      tool=_tool, mat=_mat, color=_col, tags=["build", "stairs"])
FENCE = {}
for _m, _t, _col in [("oak", "planks:oak", (160, 130, 80)), ("dark", "planks:dark", (70, 46, 26)), ("birch", "planks:birch", (200, 186, 130))]:
    FENCE[_m] = _add("fence_" + _m, _m.capitalize() + " Fence", shape="fence", **{"pass": "opaque"}, tex=_t, hardness=2, tool="axe",
                     mat="wood", color=_col, flammable=True, tags=["fence", "build"])
FENCE_GATE = _add("fence_gate", "Fence Gate", shape="gate", **{"pass": "opaque"}, tex="planks:oak", hardness=2, tool="axe",
                  mat="wood", color=(160, 130, 80), tags=["fence", "door"])
STONE_WALL = _add("stone_wall", "Stone Wall", shape="wall", **{"pass": "opaque"}, tex="cobblestone", hardness=2, tool="pickaxe",
                  color=(110, 110, 110), tags=["fence", "build"])
IRON_BARS = _add("iron_bars", "Iron Railing", shape="pane", **{"pass": "cutout"}, tex="iron_bars", hardness=5, tool="pickaxe",
                 mat="metal", color=(80, 80, 84), tags=["fence", "metal"])
CHAIN = _add("chain", "Chain", shape="chain", solid=False, **{"pass": "cutout"}, hardness=3, tool="pickaxe", mat="metal",
             color=(60, 60, 66), tags=["decor", "metal", "industrial"])
LADDER = _add("ladder", "Ladder", shape="ladder", **{"pass": "cutout"}, hardness=0.4, tool="axe", mat="wood", climb=True,
              color=(150, 110, 60), tags=["climb"])
DOOR = {}
for _m, _col, _mat in [("wood", (150, 110, 70), "wood"), ("dark", (70, 46, 26), "wood"), ("iron", (190, 190, 194), "metal"),
                       ("glass", (180, 210, 220), "glass"), ("rusty", (120, 70, 44), "metal")]:
    DOOR[_m] = _add("door_" + _m, _m.capitalize() + " Door", shape="door", **{"pass": "cutout"},
                    tex={"all": "door_" + _m + "_lower", "top": "door_" + _m + "_upper"}, hardness=3,
                    tool="axe" if _mat == "wood" else "pickaxe", mat=_mat, color=_col, tags=["door"])
FLOODGATE = _add("floodgate", "Floodgate", shape="floodgate", **{"pass": "opaque"}, opaque=True,
                 tex={"all": "floodgate_side", "top": "floodgate_top"}, hardness=5, tool="pickaxe", mat="metal",
                 color=(90, 96, 104), tags=["water", "mechanical", "industrial"])
SIGN = _add("sign", "Sign", shape="sign", solid=False, **{"pass": "cutout"}, tex="planks:oak", hardness=1, tool="axe",
            mat="wood", color=(160, 130, 80), tags=["decor", "text"])

# --------------------------------------------------------------------------
# Furniture
BED = {}
for _c, _col in [("red", (160, 39, 34)), ("blue", (53, 57, 157)), ("white", (230, 230, 230)), ("straw", (190, 160, 80)),
                 ("green", (84, 109, 27)), ("purple", (121, 42, 172))]:
    BED[_c] = _add("bed_" + _c, _c.capitalize() + " Bed", shape="bed", **{"pass": "opaque"}, tex={"all": "bed:" + _c},
                   hardness=0.5, mat="cloth", color=_col, furniture="bed", tags=["furniture", "bed"] + (["poor"] if _c == "straw" else []))
TABLE = _add("table", "Table", shape="table", **{"pass": "opaque"}, tex="planks:oak", hardness=2, tool="axe", mat="wood",
             color=(160, 130, 80), furniture="table", tags=["furniture"])
TABLE_FANCY = _add("table_fancy", "Fine Table", shape="table", **{"pass": "opaque"}, tex={"all": "planks:dark", "top": "table_cloth"},
                   hardness=2, tool="axe", mat="wood", color=(220, 220, 210), furniture="table", tags=["furniture", "luxury"])
CHAIR = _add("chair", "Chair", shape="chair", **{"pass": "opaque"}, tex="planks:oak", hardness=1.5, tool="axe", mat="wood",
             color=(160, 130, 80), furniture="seat", tags=["furniture", "seat"])
CHAIR_FANCY = _add("chair_fancy", "Upholstered Chair", shape="chair", **{"pass": "opaque"},
                   tex={"all": "planks:dark", "top": "wool:#a02722"}, hardness=1.5, tool="axe", mat="wood",
                   color=(140, 40, 40), furniture="seat", tags=["furniture", "seat", "luxury"])
STOOL = _add("stool", "Stool", shape="stool", **{"pass": "opaque"}, tex="planks:pine", hardness=1, tool="axe", mat="wood",
             color=(110, 80, 50), furniture="seat", tags=["furniture", "seat", "poor"])
BENCH = _add("bench", "Bench", shape="bench", **{"pass": "opaque"}, tex="planks:oak", hardness=1.5, tool="axe", mat="wood",
             color=(160, 130, 80), furniture="seat", tags=["furniture", "seat"])
PEW = _add("pew", "Pew", shape="pew", **{"pass": "opaque"}, tex="planks:dark", hardness=1.5, tool="axe", mat="wood",
           color=(70, 46, 26), furniture="seat", tags=["furniture", "seat", "holy"])
SOFA = _add("sofa", "Sofa", shape="sofa", **{"pass": "opaque"}, tex="sofa", hardness=1, mat="cloth", color=(90, 60, 110),
            furniture="seat", tags=["furniture", "seat", "comfort"])
COUNTER = cube("counter", "Kitchen Counter", tex={"top": "counter_top", "bottom": "planks:oak", "side": "counter_side", "front": "counter_front"},
               hardness=2, tool="axe", mat="wood", color=(180, 170, 150), furniture="counter", tags=["furniture"])
SHOP_COUNTER = cube("shop_counter", "Shop Counter", tex={"top": "planks:dark", "bottom": "planks:dark", "side": "shop_counter_side"},
                    hardness=2, tool="axe", mat="wood", color=(100, 70, 40), furniture="counter", tags=["furniture", "shop"])
DESK = cube("desk", "Desk", tex={"top": "desk_top", "bottom": "planks:dark", "side": "desk_side"}, hardness=2, tool="axe",
            mat="wood", color=(100, 70, 40), furniture="desk", tags=["furniture", "work"])
BOOKSHELF = cube("bookshelf", "Bookshelf", tex={"top": "planks:oak", "bottom": "planks:oak", "side": "bookshelf"}, hardness=1.5,
                 tool="axe", mat="wood", color=(130, 90, 50), drops="book", furniture="bookshelf", tags=["furniture", "knowledge"])
WARDROBE = cube("wardrobe", "Wardrobe", tex={"top": "planks:dark", "bottom": "planks:dark", "side": "planks:dark", "front": "wardrobe_front"},
                hardness=2, tool="axe", mat="wood", color=(80, 56, 34), container=18, furniture="wardrobe", tags=["furniture", "storage", "clothing"])
DRESSER = cube("dresser", "Dresser", tex={"top": "planks:oak", "bottom": "planks:oak", "side": "planks:oak", "front": "dresser_front"},
               hardness=2, tool="axe", mat="wood", color=(150, 110, 70), container=12, furniture="wardrobe", tags=["furniture", "storage", "clothing"])
CHEST = _add("chest", "Chest", shape="chest", **{"pass": "opaque"}, tex={"all": "chest_side", "top": "chest_top", "front": "chest_front"},
             hardness=2.5, tool="axe", mat="wood", color=(150, 100, 50), container=27, furniture="storage", tags=["furniture", "storage"])
BARREL = cube("barrel", "Barrel", tex={"top": "barrel_top", "bottom": "barrel_top", "side": "barrel_side"}, hardness=2.5,
              tool="axe", mat="wood", color=(120, 80, 50), container=18, furniture="storage", tags=["furniture", "storage"])
CRATE = cube("crate", "Crate", hardness=2, tool="axe", mat="wood", color=(170, 130, 80), container=18, furniture="storage", tags=["furniture", "storage", "poor"])
KEG = cube("keg", "Keg", tex={"top": "barrel_top", "bottom": "barrel_top", "side": "barrel_side", "front": "keg_front"}, hardness=2.5,
           tool="axe", mat="wood", color=(120, 80, 50), furniture="keg", tags=["furniture", "drink"])
STOVE = cube("stove", "Stove", tex={"top": "stove_top", "bottom": "iron_block", "side": "stove_side", "front": "stove_front"},
             hardness=3, tool="pickaxe", mat="metal", light=5, color=(50, 50, 54), furniture="stove", tags=["furniture", "cook"])
FIREPLACE = cube("fireplace", "Fireplace", tex={"top": "bricks", "bottom": "bricks", "side": "bricks", "front": "fireplace_front"},
                 hardness=2, tool="pickaxe", light=13, color=(150, 80, 66), furniture="fireplace", tags=["furniture", "warmth"])
SINK = cube("sink", "Sink", tex={"top": "sink_top", "bottom": "counter_side", "side": "counter_side", "front": "counter_front"},
            hardness=2, tool="pickaxe", color=(220, 220, 220), furniture="sink", tags=["furniture", "water", "hygiene"])
TOILET = _add("toilet", "Toilet", shape="toilet", **{"pass": "opaque"}, tex="porcelain", hardness=1.5, tool="pickaxe",
              color=(240, 240, 240), furniture="toilet", tags=["furniture", "hygiene"])
OUTHOUSE_SEAT = cube("outhouse_seat", "Privy Seat", tex={"top": "privy_top", "bottom": "planks:pine", "side": "planks:pine"},
                     hardness=1, tool="axe", mat="wood", color=(110, 80, 50), furniture="toilet", tags=["furniture", "hygiene", "poor"])
BATHTUB = _add("bathtub", "Bathtub", shape="bathtub", **{"pass": "opaque"}, tex={"all": "porcelain", "top": "bathtub_top"},
               hardness=1.5, tool="pickaxe", color=(240, 240, 240), furniture="bath", tags=["furniture", "hygiene", "luxury"])
WASH_TUB = cube("wash_tub", "Wash Tub", tex={"top": "washtub_top", "bottom": "barrel_top", "side": "barrel_side"}, hardness=1,
                tool="axe", mat="wood", color=(120, 90, 60), furniture="bath", tags=["furniture", "hygiene", "poor"])
PAINTING = _add("painting", "Painting", shape="painting", solid=False, **{"pass": "cutout"}, tex="painting", hardness=0.5,
                mat="cloth", color=(170, 140, 90), furniture="art", tags=["decor", "beauty", "luxury"])
POTTED_PLANT = _add("potted_plant", "Potted Plant", shape="potted", **{"pass": "cutout"}, tex="potted_plant", hardness=0.3,
                    mat="plant", color=(80, 140, 60), furniture="decor", tags=["decor", "beauty"])
CLOCK = cube("clock", "Grandfather Clock", tex={"top": "planks:dark", "bottom": "planks:dark", "side": "planks:dark", "front": "clock_front"},
             hardness=2, tool="axe", mat="wood", color=(80, 56, 34), furniture="decor", tags=["decor", "luxury", "mechanical"])
TERMINAL = cube("terminal", "Terminal", tex={"top": "metal_plate", "bottom": "metal_plate", "side": "terminal_side", "front": "terminal_front"},
                hardness=2, tool="pickaxe", mat="metal", light=7, color=(40, 60, 50), furniture="terminal", tags=["furniture", "modern", "knowledge"])
VENDING = cube("vending_machine", "Vending Machine", tex={"top": "metal_plate", "bottom": "metal_plate", "side": "vending_side", "front": "vending_front"},
               hardness=3, tool="pickaxe", mat="metal", light=8, color=(170, 40, 40), furniture="vendor", tags=["modern", "shop"])
CASH_REGISTER = cube("cash_register", "Register", tex={"top": "register_top", "bottom": "planks:dark", "side": "register_side", "front": "register_front"},
                     hardness=2, tool="pickaxe", mat="metal", color=(120, 110, 80), furniture="register", tags=["shop"])
THRONE = cube("throne", "Throne", tex={"top": "wool:#a02722", "bottom": "gold_block", "side": "throne_side", "front": "throne_front"},
              hardness=4, tool="pickaxe", mat="metal", color=(200, 160, 60), furniture="seat", tags=["luxury", "noble", "seat"])
ALTAR = cube("altar", "Altar", tex={"top": "altar_top", "bottom": "marble", "side": "altar_side"}, hardness=3, tool="pickaxe",
             light=4, color=(230, 220, 200), furniture="altar", tags=["holy"])
LECTERN = cube("lectern", "Lectern", tex={"top": "lectern_top", "bottom": "planks:oak", "side": "planks:oak"}, hardness=1.5,
               tool="axe", mat="wood", color=(160, 130, 80), furniture="lectern", tags=["knowledge", "holy"])
WELL = cube("well", "Well", tex={"top": "well_top", "bottom": "cobblestone", "side": "cobblestone"}, hardness=3, tool="pickaxe",
            color=(110, 110, 110), furniture="water_source", tags=["water", "civic"])
FOUNTAIN = cube("fountain", "Fountain", tex={"top": "fountain_top", "bottom": "marble", "side": "marble"}, hardness=3, tool="pickaxe",
                color=(220, 220, 220), furniture="water_source", tags=["water", "civic", "beauty"])
STATUE = cube("statue", "Statue", tex={"top": "statue_top", "bottom": "marble", "side": "statue_side", "front": "statue_front"},
              hardness=4, tool="pickaxe", color=(200, 200, 196), furniture="art", tags=["beauty", "civic", "history"])
GRAVESTONE = _add("gravestone", "Gravestone", shape="gravestone", **{"pass": "opaque"}, tex="gravestone", hardness=3,
                  tool="pickaxe", color=(120, 120, 124), furniture="grave", tags=["grave", "text"])
TARGET_DUMMY = cube("target_dummy", "Training Dummy", tex={"top": "hay_top", "bottom": "hay_top", "side": "dummy_side"}, hardness=1,
                    mat="plant", color=(190, 160, 80), furniture="training", tags=["training"])
ANIMAL_TROUGH = cube("trough", "Feed Trough", tex={"top": "trough_top", "bottom": "planks:pine", "side": "planks:pine"},
                     hardness=1.5, tool="axe", mat="wood", color=(140, 110, 60), furniture="trough", tags=["farm"])
WINDMILL_SAIL = cube("windmill_sail", "Windmill Sail", tex="sail", hardness=1, mat="cloth", opaque=False, **{"pass": "cutout"},
                     color=(230, 220, 200), tags=["mechanical", "mill"])
WATERWHEEL = cube("waterwheel", "Waterwheel Paddle", tex="planks:pine", hardness=2, tool="axe", mat="wood",
                  color=(110, 80, 50), tags=["mechanical", "mill", "water"])
CHIMNEY_TOP = cube("chimney_top", "Chimney Pot", tex={"top": "chimney_top", "bottom": "bricks", "side": "bricks"}, hardness=2,
                   tool="pickaxe", color=(150, 80, 66), tags=["build"])
BANNER = _add("banner", "Banner", shape="banner", solid=False, **{"pass": "cutout"}, tex="banner", hardness=0.5, mat="cloth",
              color=(160, 40, 40), tags=["decor", "civic"])
BOOK_PILE = _add("book_pile", "Stack of Books", shape="potted", **{"pass": "cutout"}, tex="books_pile", hardness=0.3,
                 mat="cloth", color=(120, 60, 50), drops="book", furniture="decor", tags=["knowledge", "decor"])

# --------------------------------------------------------------------------
# Profession stations. A building with a door and one of these blocks is a
# workplace/store of that profession. Each station is owned by exactly one NPC
# (tile entity 'owner') and has a tier (1..3) that unlocks better recipes.
STATION_DEFS = [
    # key, label, profession, store type, color, motif
    ("butcher_block", "Butcher Block", "butcher", "Butchery", (150, 60, 50), "cleaver"),
    ("bakery_oven", "Bakery Oven", "baker", "Bakery", (170, 100, 60), "bread"),
    ("smithing_anvil", "Smithing Anvil", "blacksmith", "Smithy", (70, 70, 76), "anvil"),
    ("carpentry_bench", "Carpentry Bench", "carpenter", "Carpentry", (150, 110, 60), "saw"),
    ("loom", "Loom", "weaver", "Weavery", (170, 140, 100), "threads"),
    ("sewing_table", "Sewing Table", "tailor", "Clothier", (160, 90, 120), "needle"),
    ("tanning_rack", "Tanning Rack", "tanner", "Tannery", (130, 90, 50), "hide"),
    ("pottery_wheel", "Pottery Wheel", "potter", "Pottery", (180, 110, 70), "pot"),
    ("kiln", "Kiln", "potter", "Kilnworks", (150, 90, 70), "flame"),
    ("glass_furnace", "Glassblower's Furnace", "glassblower", "Glassworks", (90, 140, 160), "bottle"),
    ("brewing_vat", "Brewing Vat", "brewer", "Brewery", (120, 80, 40), "mug"),
    ("alchemy_table", "Alchemy Table", "alchemist", "Apothecary", (90, 60, 120), "flask"),
    ("jeweler_bench", "Jeweler's Bench", "jeweler", "Jeweler", (200, 170, 80), "gem"),
    ("printing_press", "Printing Press", "printer", "Print Shop", (80, 80, 90), "page"),
    ("scribe_desk", "Scribe's Desk", "scribe", "Scriptorium", (120, 90, 60), "quill"),
    ("cheese_press", "Cheese Press", "cheesemaker", "Creamery", (220, 200, 120), "cheese"),
    ("soap_cauldron", "Soap Cauldron", "chandler", "Chandlery", (110, 110, 120), "bubbles"),
    ("apiary_frame", "Apiary Frame", "beekeeper", "Apiary", (220, 170, 60), "bee"),
    ("dye_vat", "Dye Vat", "dyer", "Dyeworks", (120, 60, 160), "drops"),
    ("millstone", "Millstone", "miller", "Mill", (150, 150, 150), "wheat"),
    ("stonecutter", "Stonecutter", "mason", "Masonry", (130, 130, 130), "brick"),
    ("gunsmith_bench", "Gunsmith Bench", "gunsmith", "Gunsmith", (60, 60, 60), "gun"),
    ("tinker_bench", "Tinker's Bench", "tinkerer", "Machine Shop", (150, 120, 70), "gear"),
    ("fishmonger_table", "Fishmonger Table", "fishmonger", "Fish Market", (90, 140, 170), "fish"),
    ("grocer_stall", "Grocer's Stall", "grocer", "Greengrocer", (110, 160, 70), "apple"),
    ("tavern_bar", "Tavern Bar", "barkeep", "Tavern", (110, 70, 40), "mug"),
    ("cooking_range", "Cooking Range", "cook", "Eatery", (80, 80, 84), "pan"),
    ("pawn_counter", "Pawn Counter", "pawnbroker", "Pawnshop", (100, 90, 60), "coin"),
    ("teller_counter", "Teller Counter", "banker", "Bank", (60, 90, 70), "coin"),
    ("exchange_terminal", "Exchange Terminal", "stockbroker", "Exchange", (40, 80, 60), "chart"),
    ("medical_station", "Medical Station", "doctor", "Clinic", (230, 230, 230), "cross"),
    ("holy_altar", "Sanctum Altar", "priest", "Temple", (230, 210, 160), "sun"),
    ("library_desk", "Librarian's Desk", "librarian", "Library", (120, 80, 50), "book"),
    ("general_counter", "General Counter", "merchant", "General Store", (140, 110, 70), "sack"),
    ("clothing_rack", "Clothing Rack", "clothier", "Boutique", (180, 120, 160), "shirt"),
    ("barber_chair", "Barber Chair", "barber", "Barbershop", (180, 60, 60), "scissors"),
    ("trainer_post", "Trainer's Post", "animal_trainer", "Stables", (130, 100, 60), "horseshoe"),
    ("armor_stand", "Armorer's Stand", "armorer", "Armory", (110, 110, 120), "shield"),
    ("fletcher_table", "Fletcher Table", "fletcher", "Bowyer", (150, 120, 70), "arrow"),
    ("farm_station", "Seed Bench", "farmer", "Seed Store", (120, 150, 70), "sprout"),
    ("chopping_block", "Chopping Block", "lumberjack", "Lumber Yard", (140, 100, 60), "axe"),
    ("mine_cart", "Ore Cart", "miner", "Mining Office", (90, 90, 96), "pick"),
    ("guard_post", "Guard Post", "guard", "Guardhouse", (100, 100, 110), "sword"),
    ("noble_desk", "Noble's Writing Desk", "noble", "Manor Office", (120, 40, 60), "crown"),
    ("music_stand", "Music Stand", "musician", "Music Hall", (110, 80, 60), "note"),
    ("school_desk", "Teacher's Desk", "teacher", "School", (130, 100, 70), "abc"),
    ("florist_bench", "Florist Bench", "florist", "Florist", (200, 110, 160), "flower"),
    ("ceo_desk", "Executive Desk", "executive", "Bank HQ", (40, 40, 50), "chart"),
    ("builder_table", "Builder's Table", "builder", "Builders' Guild", (160, 130, 90), "hammer"),
    ("fishing_dock", "Fishing Rack", "fisher", "Fishery", (120, 110, 90), "fish"),
    ("hunter_rack", "Hunter's Rack", "hunter", "Hunting Lodge", (110, 90, 60), "bow"),
    ("shepherd_post", "Shearing Post", "shepherd", "Wool Farm", (220, 220, 210), "wool"),
    ("realtor_desk", "Land Registry", "clerk", "Town Hall", (150, 120, 90), "scroll"),
]
STATIONS = {}
PROFESSION_TO_STATION = {}
for _k, _label, _prof, _store, _col, _motif in STATION_DEFS:
    STATIONS[_k] = _add(_k, _label, shape="station", **{"pass": "opaque"},
                        tex={"top": "st_top:" + _k, "bottom": "planks:dark", "side": "st_side:" + _k, "front": "st_front:" + _k},
                        hardness=3, tool="axe", mat="wood", color=_col, station={"profession": _prof, "store": _store, "motif": _motif},
                        container=27, tags=["station", "work"])
    PROFESSION_TO_STATION.setdefault(_prof, _k)

# (new blocks only ever go on the end: chunks on disk store ids)
# A waypoint: a glowing marker stone.  The one the player last set down is where they respawn; its marker shows
# through the world (O), and L takes them back to it.
WAYPOINT = _add("waypoint", "Waypoint", tex={"top": "waypoint_top", "side": "waypoint_side", "bottom": "waypoint_bottom"}, hardness=1.2,
                mat="stone", light=10, color=(90, 150, 230), tags=["waypoint", "light"], value=8)

# --------------------------------------------------------------------------
# Generation version 2 (worlds, flora, cultures, NPC builders and explorers).  Appended: ids above never move.
# -- trees: new woods and foliage (registered in LOG / LEAVES so everything that knows trees knows these)
for _w, _col in [("redwood", (140, 70, 50)), ("cherry", (120, 70, 66)), ("palm", (150, 120, 80)), ("maple", (130, 96, 70))]:
    WOOD_COLORS[_w] = _col
    LOG[_w] = _add("log_" + _w, _w.capitalize() + (" Trunk" if _w == "palm" else " Log"),
                   tex={"top": "log_top:" + _w, "bottom": "log_top:" + _w, "side": "log_side:" + _w}, hardness=2.0, tool="axe",
                   mat="wood", color=_col, flammable=True, tags=["wood", "log", "natural"])
for _w, _col, _tint in [("maple", (178, 52, 34), None), ("golden", (222, 170, 46), None), ("spruce", (40, 78, 58), "foliage"),
                        ("willow", (96, 140, 60), "foliage"), ("redwood", (44, 86, 44), "foliage"), ("palm", (70, 130, 50), "foliage")]:
    LEAVES[_w] = _add("leaves_" + _w, _w.capitalize() + (" Needles" if _w in ("spruce", "redwood") else (" Fronds" if _w == "palm" else " Leaves")),
                      shape="cube", solid=True, opaque=False, **{"pass": "cutout"}, tex="leaves:" + _w, hardness=0.2, tool="shears",
                      mat="leaves", tint=_tint, color=_col, flammable=True, drops="leaf_litter", tags=["leaves", "natural", "foliage"])
PLANKS["cherry"] = cube("planks_cherry", "Cherry Planks", tex="planks:cherry", hardness=2.0, tool="axe", mat="wood", color=(176, 100, 90),
                        flammable=True, tags=["wood", "build", "luxury"])
PLANKS["redwood"] = cube("planks_redwood", "Redwood Planks", tex="planks:redwood", hardness=2.0, tool="axe", mat="wood", color=(150, 76, 52),
                         flammable=True, tags=["wood", "build"])
# -- ground cover
GRASS_TIP = _add("grass_tip", "Tall Grass", shape="cross", solid=False, **{"pass": "cutout"}, tex="grass_tip", hardness=0, mat="plant",
                 tint="grass", color=(96, 150, 64), replaceable=True, drops=None, tags=["plant", "foliage", "cover", "upper"])
LEAF_LITTER = _add("leaf_litter", "Leaf Litter", shape="carpet", tex="leaf_litter", hardness=0.05, mat="plant", color=(150, 90, 40),
                   replaceable=True, flammable=True, tags=["natural", "plant", "litter"])
MOSS_CARPET = _add("moss_carpet", "Moss Carpet", shape="carpet", tex="moss_carpet", hardness=0.05, mat="plant", color=(84, 116, 52),
                   replaceable=True, tags=["natural", "plant", "litter"])
PEBBLES = _add("pebbles", "Pebbles", shape="carpet", tex="pebbles", hardness=0.1, tool="shovel", mat="gravel", color=(136, 132, 126),
               replaceable=True, drops="pebble", tags=["natural", "stone", "litter"])
CATTAIL = _add("cattail", "Cattails", shape="cross", solid=False, **{"pass": "cutout"}, tex="cattail", hardness=0, mat="plant",
               color=(110, 120, 60), replaceable=True, drops="reed", tags=["plant", "cover", "water_plant"])
GLOW_LICHEN = _add("glow_lichen", "Glow Lichen", shape="vine", solid=False, **{"pass": "cutout"}, tex="glow_lichen", hardness=0.1,
                   mat="plant", light=7, color=(150, 200, 150), replaceable=True, drops=None, tags=["plant", "cave"])
BAMBOO = _add("bamboo", "Bamboo", shape="pole", **{"pass": "cutout"}, tex={"all": "bamboo", "top": "bamboo_top"}, hardness=0.8,
              tool="axe", mat="plant", color=(110, 160, 60), flammable=True, tags=["plant", "natural", "bamboo"])
TERRA = {}
for _c, _col in [("orange", (170, 96, 46)), ("yellow", (186, 136, 56)), ("cream", (210, 180, 150)), ("brown", (96, 66, 50)),
                 ("red", (150, 68, 52))]:
    TERRA[_c] = cube("terracotta_" + _c, _c.capitalize() + " Terracotta", tex="terracotta:" + "#%02x%02x%02x" % _col, hardness=1.25,
                     tool="pickaxe", color=_col, tags=["natural", "build", "terracotta"])
# -- the lost civilisation (precursor ruins, vaults, temples): weathered grey stone, gold inlay, blue rune light
ANCIENT_BRICKS = cube("ancient_bricks", "Ancient Bricks", hardness=4, tool="pickaxe", color=(134, 138, 140), tags=["stone", "build", "ancient"])
ANCIENT_MOSSY = cube("ancient_bricks_mossy", "Mossy Ancient Bricks", hardness=4, tool="pickaxe", color=(110, 128, 104),
                     tags=["stone", "build", "ancient", "old"])
ANCIENT_CRACKED = cube("ancient_bricks_cracked", "Cracked Ancient Bricks", hardness=3.5, tool="pickaxe", color=(120, 122, 124),
                       tags=["stone", "build", "ancient", "old"])
ANCIENT_TILES = cube("ancient_tiles", "Ancient Floor Tiles", hardness=4, tool="pickaxe", color=(170, 168, 160), tags=["floor", "ancient"])
ANCIENT_GLYPHS = cube("ancient_glyphs", "Carved Glyph Stone", hardness=4, tool="pickaxe", color=(150, 146, 130),
                      tags=["stone", "build", "ancient", "history"], value=6)
ANCIENT_PILLAR = cube("ancient_pillar", "Ancient Pillar", tex={"top": "ancient_pillar_top", "bottom": "ancient_pillar_top",
                                                              "side": "ancient_pillar"}, hardness=4, tool="pickaxe",
                      color=(176, 172, 160), tags=["stone", "build", "ancient"])
ANCIENT_TRIM = cube("ancient_trim", "Gilded Trim Stone", hardness=4, tool="pickaxe", color=(190, 160, 90),
                    tags=["stone", "build", "ancient", "luxury"], value=12)
RUNE_LAMP = cube("rune_lamp", "Rune Lamp", hardness=3, tool="pickaxe", light=13, color=(170, 220, 240), tags=["ancient", "light"], value=20)
ANCIENT_CORE = cube("ancient_core", "Ancient Core", hardness=30, tool="pickaxe", light=15, color=(190, 235, 255),
                    tags=["ancient", "light", "relic", "luxury"], value=400)
JADE = cube("jade_block", "Jade", hardness=3, tool="pickaxe", color=(70, 150, 110), tags=["stone", "build", "luxury", "ancient"], value=14)
# -- NeoTokyo and the 2026 city
PAPER_SCREEN = cube("paper_screen", "Paper Screen", hardness=0.4, tool="axe", mat="cloth", opaque=False, **{"pass": "cutout"},
                    color=(236, 228, 206), flammable=True, tags=["build", "neo", "screen"])
TATAMI = cube("tatami", "Tatami", hardness=0.6, mat="plant", color=(186, 180, 110), flammable=True, tags=["floor", "neo"])
LACQUER = cube("lacquer_red", "Lacquered Wood", hardness=2.0, tool="axe", mat="wood", color=(178, 40, 34), flammable=True,
               tags=["wood", "build", "neo", "holy"])
ROOF["kawara"] = cube("roof_kawara", "Kawara Roof Tiles", tex="roof:kawara", hardness=1.5, tool="pickaxe", color=(58, 64, 80),
                      tags=["roof", "build", "neo"])
STAIRS["kawara"] = _add("stairs_kawara", "Kawara Stairs", shape="stairs", **{"pass": "opaque"}, tex="roof:kawara", hardness=1.5,
                        tool="pickaxe", mat="stone", color=(58, 64, 80), tags=["build", "stairs"])
for _c, _col in [("red", (255, 60, 60)), ("blue", (70, 110, 255)), ("purple", (190, 80, 255))]:
    NEON[_c] = cube("neon_" + _c, _c.capitalize() + " Neon", tex="neon:" + "#%02x%02x%02x" % _col, hardness=0.5, mat="glass",
                    light=11, color=_col, tags=["decor", "modern", "light"])
GLASS_TEAL = cube("glass_teal", "Curtain Glass", hardness=0.3, mat="glass", opaque=False, **{"pass": "blend"}, color=(80, 150, 160),
                  drops=None, tags=["build", "glass", "modern"])
STEEL_WINDOW = cube("steel_window", "Steel-Framed Window", hardness=0.5, mat="glass", opaque=False, **{"pass": "cutout"},
                    color=(170, 196, 210), drops=None, tags=["build", "glass", "modern"])
FACADE_PANEL = cube("facade_panel", "Facade Panel", hardness=1.8, tool="pickaxe", color=(200, 202, 204), tags=["build", "modern"])
ZEBRA = cube("asphalt_zebra", "Crosswalk", tex="zebra", hardness=1.5, tool="pickaxe", color=(120, 120, 122), tags=["road", "modern"])
LED_PANEL = cube("led_panel", "LED Panel", hardness=0.5, mat="glass", light=15, color=(240, 244, 250), tags=["light", "modern"])
PLANTER = cube("planter", "Planter", tex={"top": "planter_top", "bottom": "concrete:gray", "side": "planter_side"}, hardness=1.5,
               tool="pickaxe", color=(120, 120, 116), furniture="decor", tags=["decor", "modern", "beauty"])
TRAFFIC_LIGHT = _add("traffic_light", "Traffic Light", shape="signal", **{"pass": "cutout"},
                     tex={"all": "lamp_post", "top": "signal_box", "front": "signal_face"}, hardness=2, tool="pickaxe", mat="metal",
                     light=6, color=(40, 40, 44), tags=["road", "modern", "light"])
HANGING_LANTERN = _add("hanging_lantern", "Hanging Lantern", shape="hanging", solid=False, **{"pass": "cutout"},
                       tex={"all": "hanging_lantern", "top": "chain"}, hardness=0.5, mat="metal", light=14, color=(240, 190, 100),
                       tags=["light", "decor", "cozy"])
PAPER_LANTERN = _add("paper_lantern", "Paper Lantern", shape="hanging", solid=False, **{"pass": "cutout"},
                     tex={"all": "paper_lantern", "top": "chain"}, hardness=0.3, mat="cloth", light=13, color=(220, 60, 40),
                     flammable=True, tags=["light", "decor", "neo"])
# -- the café
COFFEE_CUP = _add("coffee_cup", "Coffee Cup", shape="cup", solid=False, **{"pass": "cutout"}, tex="coffee_cup", hardness=0.1,
                  mat="glass", color=(236, 230, 220), tags=["decor", "cafe"])
MENU_BOARD = _add("menu_board", "Menu Board", shape="sign", solid=False, **{"pass": "cutout"}, tex="menu_board", hardness=1, tool="axe",
                  mat="wood", color=(40, 44, 40), tags=["decor", "text", "cafe"])
BAR_STOOL = _add("bar_stool", "Bar Stool", shape="stool", **{"pass": "opaque"}, tex={"all": "bar_stool", "top": "bar_stool_top"},
                 hardness=1, tool="pickaxe", mat="metal", color=(60, 50, 44), furniture="seat", tags=["furniture", "seat", "modern", "cafe"])
CAFE_TABLE = _add("cafe_table", "Café Table", shape="table", **{"pass": "opaque"}, tex={"all": "planks:dark", "top": "cafe_table_top"},
                  hardness=2, tool="axe", mat="wood", color=(86, 60, 40), furniture="table", tags=["furniture", "cafe"])
# -- builders and travellers
SCAFFOLD = _add("scaffolding", "Scaffolding", shape="scaffold", solid=False, **{"pass": "cutout"}, tex={"all": "scaffold", "top": "scaffold_top"},
                hardness=0.3, tool="axe", mat="wood", color=(190, 160, 100), climb=True, flammable=True, tags=["build", "scaffold"])
CAMPFIRE = _add("campfire", "Campfire", shape="campfire", **{"pass": "cutout"}, tex={"all": "campfire_log", "top": "campfire_fire"},
                hardness=1, tool="axe", mat="wood", light=14, color=(230, 120, 40), damage=1, furniture="fireplace",
                tags=["light", "warmth", "camp"])
BEDROLL = _add("bedroll", "Bedroll", shape="bed", **{"pass": "opaque"}, tex={"all": "bed:bedroll"}, hardness=0.3, mat="cloth",
               color=(96, 110, 70), furniture="bed", tags=["furniture", "bed", "camp", "poor"])
CAIRN = _add("cairn", "Trail Cairn", shape="potted", **{"pass": "cutout"}, tex="cairn", hardness=0.6, tool="pickaxe", color=(140, 136, 128),
             tags=["camp", "trail", "decor"])

# -- profession stations of generation 2 (appended to STATION_DEFS once created, so everything that lists stations sees them)
STATION_DEFS_V2 = [
    ("espresso_machine", "Espresso Machine", "barista", "Coffee Shop", (96, 64, 52), "cup"),
    ("cartographer_table", "Cartographer's Table", "explorer", "Explorers' Lodge", (150, 128, 88), "compass"),
    ("noodle_counter", "Noodle Counter", "noodle_chef", "Noodle Bar", (176, 64, 44), "bowl"),
    ("arcade_cabinet", "Arcade Cabinet", "arcade_keeper", "Arcade", (70, 46, 130), "joystick"),
    ("curator_desk", "Curator's Desk", "curator", "Museum", (116, 94, 72), "relic"),
    ("konbini_counter", "Convenience Counter", "cashier", "Convenience Store", (60, 140, 120), "sack"),
]
for _k, _label, _prof, _store, _col, _motif in STATION_DEFS_V2:
    STATIONS[_k] = _add(_k, _label, shape="station", **{"pass": "opaque"},
                        tex={"top": "st_top:" + _k, "bottom": "planks:dark", "side": "st_side:" + _k, "front": "st_front:" + _k},
                        hardness=3, tool="axe", mat="wood", color=_col, station={"profession": _prof, "store": _store, "motif": _motif},
                        container=27, tags=["station", "work"])
    PROFESSION_TO_STATION.setdefault(_prof, _k)
STATION_DEFS = STATION_DEFS + STATION_DEFS_V2

# The NPC Display Stand: a shallow alien plate that holds a person in a floating stasis field (sim/display.py).
# Appended: ids above never move.  Never generated in any world.
DISPLAY_STAND = _add("display_stand", "NPC Display Stand", shape="plate", **{"pass": "opaque"},
                     tex={"top": "display_top", "side": "display_side", "bottom": "display_side", "front": "display_emit"},
                     hardness=3.0, tool="pickaxe", mat="metal", light=6, color=(60, 200, 230),
                     tags=["alien", "device", "display", "metal"], value=20)

NUM_BLOCKS = len(BLOCKS)
assert NUM_BLOCKS < 65535

# Fast lookup tables (lists indexed by id)
SOLID = [b["solid"] for b in BLOCKS]
OPAQUE = [b["opaque"] for b in BLOCKS]
SHAPE = [b["shape"] for b in BLOCKS]
LIGHT = [b["light"] for b in BLOCKS]
HARDNESS = [b["hardness"] for b in BLOCKS]
REPLACEABLE = [b["replaceable"] for b in BLOCKS]
CLIMB = [b["climb"] for b in BLOCKS]
IS_LIQUID = [b["shape"] == "liquid" for b in BLOCKS]
IS_LEAVES = ["leaves" in b["tags"] for b in BLOCKS]
IS_COVER = [("cover" in b["tags"] or "foliage" in b["tags"]) for b in BLOCKS]
IS_DOOR = [b["shape"] == "door" for b in BLOCKS]
IS_STATION = [b["station"] is not None for b in BLOCKS]
IS_FENCE_LIKE = [b["shape"] in ("fence", "wall", "pane", "gate") for b in BLOCKS]
CONTAINER = [b["container"] for b in BLOCKS]
FURNITURE = [b["furniture"] for b in BLOCKS]
COLOR = [b["color"] for b in BLOCKS]


def bid(name):
    return BY_NAME[name]["id"]


def block_name(i):
    if 0 <= i < NUM_BLOCKS:
        return BLOCKS[i]["name"]
    return "air"


# --------------------------------------------------------------------------
# Collision shapes. neighbor(dx, dz) -> block id at same y used for fence-like
# connections. Returns list of (x0, y0, z0, x1, y1, z1) in block-local space.
_PANEL = 3.0 / 16.0


def _side_box(side, thick):
    if side == N:
        return (0.0, 0.0, 0.0, 1.0, 1.0, thick)
    if side == S:
        return (0.0, 0.0, 1.0 - thick, 1.0, 1.0, 1.0)
    if side == E:
        return (1.0 - thick, 0.0, 0.0, 1.0, 1.0, 1.0)
    return (0.0, 0.0, 0.0, thick, 1.0, 1.0)


def _connects(nid):
    if nid <= 0 or nid >= NUM_BLOCKS:
        return False
    if IS_FENCE_LIKE[nid]:
        return True
    return OPAQUE[nid] and SHAPE[nid] in ("cube", "station")


def collision_boxes(block_id, meta, neighbor=None):
    shape = SHAPE[block_id]
    if not SOLID[block_id]:
        return ()
    if shape in ("cube", "station"):
        return ((0.0, 0.0, 0.0, 1.0, 1.0, 1.0),)
    if shape == "slab":
        if meta & 1:
            return ((0.0, 0.5, 0.0, 1.0, 1.0, 1.0),)
        return ((0.0, 0.0, 0.0, 1.0, 0.5, 1.0),)
    if shape == "stairs":
        f = meta & 3
        up = meta & 4
        y0, y1 = (0.5, 1.0) if up else (0.0, 0.5)
        sy0, sy1 = (0.0, 0.5) if up else (0.5, 1.0)
        base = (0.0, y0, 0.0, 1.0, y1, 1.0)
        if f == N:
            step = (0.0, sy0, 0.0, 1.0, sy1, 0.5)
        elif f == S:
            step = (0.0, sy0, 0.5, 1.0, sy1, 1.0)
        elif f == E:
            step = (0.5, sy0, 0.0, 1.0, sy1, 1.0)
        else:
            step = (0.0, sy0, 0.0, 0.5, sy1, 1.0)
        return (base, step)
    if shape in ("farmland",):
        return ((0.0, 0.0, 0.0, 1.0, 15.0 / 16.0, 1.0),)
    if shape == "carpet":
        return ((0.0, 0.0, 0.0, 1.0, 1.0 / 16.0, 1.0),)
    if shape == "plate":
        return ((0.0, 0.0, 0.0, 1.0, 3.0 / 16.0, 1.0),)           # the NPC Display Stand (web/js/shapes.js: the same box)
    if shape == "layer":
        h = (meta & 7) / 8.0
        if h <= 0:
            return ()
        return ((0.0, 0.0, 0.0, 1.0, h, 1.0),)
    if shape == "bed":
        return ((0.0, 0.0, 0.0, 1.0, 9.0 / 16.0, 1.0),)
    if shape == "chest":
        return ((1 / 16.0, 0.0, 1 / 16.0, 15 / 16.0, 14 / 16.0, 15 / 16.0),)
    if shape == "table":
        t = 2.0 / 16.0
        return ((0.0, 13.0 / 16.0, 0.0, 1.0, 1.0, 1.0),
                (0.0, 0.0, 0.0, t, 13 / 16.0, t), (1 - t, 0.0, 0.0, 1.0, 13 / 16.0, t),
                (0.0, 0.0, 1 - t, t, 13 / 16.0, 1.0), (1 - t, 0.0, 1 - t, 1.0, 13 / 16.0, 1.0))
    if shape in ("chair", "pew", "sofa"):
        f = meta & 3
        seat = (1 / 16.0, 0.0, 1 / 16.0, 15 / 16.0, 0.5, 15 / 16.0) if shape == "chair" else (0.0, 0.0, 0.0, 1.0, 0.5, 1.0)
        # backrest sits on the side opposite to where the sitter faces
        back_side = (f + 2) % 4
        bx = _side_box(back_side, 3.0 / 16.0)
        back = (bx[0], 0.5, bx[2], bx[3], 1.0 if shape != "sofa" else 0.875, bx[5])
        return (seat, back)
    if shape == "stool":
        return ((3 / 16.0, 0.0, 3 / 16.0, 13 / 16.0, 10 / 16.0, 13 / 16.0),)
    if shape == "bench":
        return ((0.0, 0.0, 2 / 16.0, 1.0, 0.5, 14 / 16.0),)
    if shape == "toilet":
        return ((3 / 16.0, 0.0, 3 / 16.0, 13 / 16.0, 12 / 16.0, 13 / 16.0),)
    if shape == "bathtub":
        return ((0.0, 0.0, 0.0, 1.0, 10 / 16.0, 1.0),)
    if shape == "cactus":
        return ((1 / 16.0, 0.0, 1 / 16.0, 15 / 16.0, 1.0, 15 / 16.0),)
    if shape in ("lamp_post", "pole", "signal"):
        return ((6 / 16.0, 0.0, 6 / 16.0, 10 / 16.0, 1.0, 10 / 16.0),)
    if shape in ("brazier", "campfire"):
        return ((2 / 16.0, 0.0, 2 / 16.0, 14 / 16.0, 12 / 16.0, 14 / 16.0),)
    if shape == "potted":
        return ((5 / 16.0, 0.0, 5 / 16.0, 11 / 16.0, 7 / 16.0, 11 / 16.0),)
    if shape == "gravestone":
        f = meta & 3
        if f in (N, S):
            return ((2 / 16.0, 0.0, 6 / 16.0, 14 / 16.0, 15 / 16.0, 10 / 16.0),)
        return ((6 / 16.0, 0.0, 2 / 16.0, 10 / 16.0, 15 / 16.0, 14 / 16.0),)
    if shape == "pipe":
        ax = meta & 3
        a, b = 5 / 16.0, 11 / 16.0
        if ax == 1:
            return ((0.0, a, a, 1.0, b, b),)
        if ax == 2:
            return ((a, a, 0.0, b, b, 1.0),)
        return ((a, 0.0, a, b, 1.0, b),)
    if shape == "ladder":
        # meta = direction the ladder faces; the panel rests against the wall behind it
        return (_side_box((meta + 2) & 3, _PANEL),)
    if shape == "door":
        f = meta & 3
        if meta & 4:  # open: panel swings to the hinge side
            side = (f + (1 if (meta & 8) else 3)) % 4
            return (_side_box(side, _PANEL),)
        return (_side_box(f, _PANEL),)
    if shape == "floodgate":
        if meta & 4:
            return ()
        return ((0.0, 0.0, 0.0, 1.0, 1.0, 1.0),)
    if shape == "gate":
        if meta & 4:
            return ()
        if meta & 1:  # axis along z -> blocks east-west travel
            return ((6 / 16.0, 0.0, 0.0, 10 / 16.0, 1.5, 1.0),)
        return ((0.0, 0.0, 6 / 16.0, 1.0, 1.5, 10 / 16.0),)
    if shape in ("fence", "wall", "pane"):
        if shape == "fence":
            a, b, h = 6 / 16.0, 10 / 16.0, 1.5
        elif shape == "wall":
            a, b, h = 4 / 16.0, 12 / 16.0, 1.5
        else:
            a, b, h = 7 / 16.0, 9 / 16.0, 1.0
        boxes = [(a, 0.0, a, b, h, b)]
        if neighbor is not None:
            if _connects(neighbor(0, -1)):
                boxes.append((a, 0.0, 0.0, b, h, a))
            if _connects(neighbor(0, 1)):
                boxes.append((a, 0.0, b, b, h, 1.0))
            if _connects(neighbor(1, 0)):
                boxes.append((b, 0.0, a, 1.0, h, b))
            if _connects(neighbor(-1, 0)):
                boxes.append((0.0, 0.0, a, a, h, b))
        return tuple(boxes)
    # cross, crop, flower, torch, lantern, liquid, sign, painting, vine, chain ...
    return ()


def top_height(block_id, meta):
    """Height of the walkable top surface of a block (0..1.5), or None."""
    boxes = collision_boxes(block_id, meta)
    if not boxes:
        return None
    return max(b[4] for b in boxes)


def client_registry():
    """Compact registry sent to the browser client."""
    out = []
    for b in BLOCKS:
        out.append({
            "id": b["id"], "name": b["name"], "label": b["label"], "shape": b["shape"],
            "solid": b["solid"], "opaque": b["opaque"], "pass": b["pass"], "tex": b["tex"],
            "hardness": b["hardness"], "tool": b["tool"], "light": b["light"], "tint": b["tint"],
            "mat": b["mat"], "color": b["color"], "climb": b["climb"], "tags": b["tags"],
            "station": b["station"], "container": b["container"], "furniture": b["furniture"],
            "damage": b["damage"], "replaceable": b["replaceable"],
        })
    return out
