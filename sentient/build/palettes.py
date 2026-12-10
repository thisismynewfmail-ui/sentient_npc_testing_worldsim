"""Architectural palettes per culture and wealth tier (0 destitute .. 4 luxury).

A palette is the 'prefab parts' vocabulary: which blocks form foundations,
walls, trims, floors, roofs, windows, doors, lights and furniture.  Every
neighbourhood draws a variant (accent colours, roof colour, window style), so
districts are distinct while the town stays culturally coherent.
"""
import random

from ..world import blocks as B
from ..core.rng import str_hash

b = B.bid
P = B.PLASTER
C = B.CONCRETE
R = B.ROOF
ST = B.STAIRS
W = B.WOOL
BED = B.BED


def _base(**kw):
    d = {
        "found": b("cobblestone"), "wall": b("planks_oak"), "wall2": None, "corner": B.LOG["oak"], "trim": None,
        "floor": b("planks_oak"), "ceil": b("planks_oak"), "roof": R["shingle"], "roof_st": ST["shingle"],
        "roof_kind": "gable", "window": b("window_frame"), "door": B.DOOR["wood"], "fence": B.FENCE["oak"],
        "light_in": b("torch"), "light_out": b("torch"), "bed": BED["red"], "table": b("table"), "chair": b("chair"),
        "storage": b("chest"), "stove": b("fireplace"), "toilet": b("outhouse_seat"), "bath": b("wash_tub"),
        "carpet": None, "decor": [], "yard": b("grass"), "path": b("path"), "stairs_in": ST["oak"],
        "chimney": True, "awning": W["red"], "win_style": "pairs", "stilts": False, "parapet": False,
        "overhang": 1, "floors": (1, 2), "wardrobe": b("dresser"), "rail": B.FENCE["oak"], "sofa": None,
        "sink": None, "counter": b("counter"), "art": None, "plant": b("potted_plant"),
    }
    d.update(kw)
    return d


def _tiers_hearth():
    return [
        _base(found=b("cobblestone"), wall=B.PLANKS["pine"], corner=B.LOG["oak"], floor=b("dirt"), ceil=B.PLANKS["pine"],
              roof=b("thatch"), roof_st=ST["thatch"], window=0, door=B.DOOR["wood"], bed=BED["straw"], table=b("table"),
              chair=b("stool"), storage=b("crate"), stove=b("fireplace"), win_style="small", floors=(1, 1), wardrobe=b("crate"),
              decor=[b("barrel")], light_in=b("candle")),
        _base(found=b("cobblestone"), wall=b("timber_frame"), corner=B.LOG["oak"], floor=B.PLANKS["oak"], roof=b("thatch"),
              roof_st=ST["thatch"], window=b("window_frame"), bed=BED["red"], chair=b("stool"), win_style="small", floors=(1, 1),
              decor=[b("barrel"), b("potted_plant")]),
        _base(found=b("cobblestone"), wall=P["cream"], wall2=b("timber_frame"), corner=B.LOG["oak"], floor=B.PLANKS["oak"],
              roof=R["red"], roof_st=ST["red"], window=b("window_frame"), bed=BED["blue"], floors=(1, 2), carpet=B.CARPET["red"],
              decor=[b("potted_plant"), b("bookshelf")], light_in=b("lantern")),
        _base(found=b("stone_bricks"), wall=b("stone_bricks"), wall2=b("timber_cross"), corner=B.LOG["dark"], trim=B.PLANKS["dark"],
              floor=b("parquet"), roof=R["slate"], roof_st=ST["slate"], window=b("window_frame"), bed=BED["green"], floors=(2, 2),
              carpet=B.CARPET["green"], chair=b("chair"), sofa=b("sofa"), decor=[b("bookshelf"), b("clock"), b("potted_plant")],
              light_in=b("lantern"), bath=b("wash_tub"), wardrobe=b("wardrobe"), art=b("painting")),
        _base(found=b("stone_bricks"), wall=P["white"], wall2=b("timber_cross"), corner=b("stone_bricks"), trim=B.PLANKS["dark"],
              floor=b("parquet"), roof=R["slate"], roof_st=ST["slate"], window=b("glass"), bed=BED["purple"], floors=(2, 3),
              carpet=B.CARPET["purple"], table=b("table_fancy"), chair=b("chair_fancy"), sofa=b("sofa"), win_style="tall",
              decor=[b("bookshelf"), b("clock"), b("potted_plant")], light_in=b("lantern"), bath=b("bathtub"),
              toilet=b("toilet"), wardrobe=b("wardrobe"), art=b("painting")),
    ]


def _tiers_iron():
    return [
        _base(found=b("slag"), wall=b("rusted_iron"), wall2=b("scrap_heap"), corner=b("rusted_iron"), floor=b("cracked_earth"),
              ceil=b("metal_plate"), roof=R["tin"], roof_st=ST["tin"], roof_kind="shed", window=0, door=B.DOOR["rusty"],
              bed=BED["straw"], chair=b("stool"), storage=b("crate"), stove=b("stove"), win_style="small", floors=(1, 1),
              wardrobe=b("crate"), light_in=b("candle"), light_out=b("brazier"), chimney=False, overhang=0, fence=b("iron_bars")),
        _base(found=b("cobblestone"), wall=b("dirty_bricks"), corner=b("dirty_bricks"), floor=B.PLANKS["pine"], roof=R["tin"],
              roof_st=ST["tin"], roof_kind="gable", window=b("window_frame"), door=B.DOOR["wood"], bed=BED["straw"], chair=b("stool"),
              storage=b("crate"), stove=b("stove"), win_style="small", floors=(1, 2), light_in=b("lantern"), light_out=b("lantern"),
              overhang=0),
        _base(found=b("stone_bricks"), wall=b("bricks"), corner=b("dirty_bricks"), trim=b("metal_plate"), floor=B.PLANKS["oak"],
              roof=R["slate"], roof_st=ST["slate"], window=b("glass"), door=B.DOOR["dark"], bed=BED["blue"], stove=b("stove"),
              floors=(2, 3), light_in=b("lantern"), light_out=b("street_lamp"), carpet=B.CARPET["brown"], overhang=0,
              decor=[b("clock"), b("bookshelf")]),
        _base(found=b("stone_bricks"), wall=b("bricks"), wall2=b("brass_block"), corner=b("stone_bricks"), trim=b("brass_block"),
              floor=b("parquet"), roof=R["slate"], roof_st=ST["slate"], window=b("glass"), door=B.DOOR["iron"], bed=BED["red"],
              stove=b("stove"), floors=(2, 3), win_style="tall", light_in=b("lamp_block"), light_out=b("street_lamp"),
              sofa=b("sofa"), decor=[b("clock"), b("bookshelf"), b("gear_block")], art=b("painting"), overhang=0,
              toilet=b("toilet"), bath=b("bathtub"), wardrobe=b("wardrobe")),
        _base(found=b("polished_granite"), wall=b("polished_granite"), wall2=b("bricks"), corner=b("brass_block"),
              trim=b("brass_block"), floor=b("parquet"), roof=R["green"], roof_st=ST["green"], window=b("glass"),
              door=B.DOOR["iron"], bed=BED["purple"], table=b("table_fancy"), chair=b("chair_fancy"), stove=b("stove"),
              floors=(3, 3), win_style="tall", light_in=b("lamp_block"), light_out=b("street_lamp"), sofa=b("sofa"),
              decor=[b("clock"), b("bookshelf"), b("potted_plant")], art=b("painting"), overhang=0, toilet=b("toilet"),
              bath=b("bathtub"), wardrobe=b("wardrobe")),
    ]


def _tiers_sun():
    return [
        _base(found=b("sandstone"), wall=b("adobe"), corner=b("adobe"), floor=b("sand"), ceil=B.PLANKS["acacia"],
              roof=b("adobe"), roof_st=ST["sandstone"], roof_kind="flat", window=0, bed=BED["straw"], chair=b("stool"),
              storage=b("crate"), stove=b("stove"), win_style="small", floors=(1, 1), chimney=False, parapet=True, overhang=0,
              light_in=b("candle"), light_out=b("brazier"), wardrobe=b("crate")),
        _base(found=b("sandstone"), wall=b("adobe"), corner=b("sandstone"), floor=B.PLANKS["acacia"], ceil=B.PLANKS["acacia"],
              roof=b("sandstone"), roof_st=ST["sandstone"], roof_kind="flat", window=b("window_frame"), bed=BED["red"],
              chair=b("stool"), stove=b("stove"), win_style="small", floors=(1, 2), chimney=False, parapet=True, overhang=0,
              light_in=b("lantern"), light_out=b("lantern"), carpet=B.CARPET["orange"]),
        _base(found=b("sandstone_bricks"), wall=b("sandstone_bricks"), corner=b("sandstone"), trim=b("terracotta"),
              floor=b("checker_tiles"), ceil=B.PLANKS["acacia"], roof=R["terracotta"], roof_st=ST["terracotta"], roof_kind="flat",
              window=b("window_frame"), bed=BED["blue"], floors=(2, 2), chimney=False, parapet=True, overhang=0,
              carpet=B.CARPET["red"], light_in=b("lantern"), light_out=b("lantern"), decor=[b("potted_plant")]),
        _base(found=b("sandstone_bricks"), wall=P["white"], corner=b("sandstone_bricks"), trim=b("gold_block"),
              floor=b("marble_tiles"), roof=R["blue"], roof_st=ST["blue"], roof_kind="dome", window=b("stained_glass"),
              bed=BED["purple"], floors=(2, 2), chimney=False, parapet=True, overhang=0, carpet=B.CARPET["purple"],
              sofa=b("sofa"), light_in=b("lantern"), light_out=b("lantern"), decor=[b("potted_plant"), b("bookshelf")],
              art=b("painting"), bath=b("bathtub"), toilet=b("toilet"), wardrobe=b("wardrobe"), table=b("table_fancy")),
        _base(found=b("marble"), wall=b("marble"), corner=b("column_marble"), trim=b("gold_block"), floor=b("marble_tiles"),
              roof=R["blue"], roof_st=ST["blue"], roof_kind="dome", window=b("stained_glass"), bed=BED["purple"], floors=(2, 3),
              chimney=False, parapet=True, overhang=0, carpet=B.CARPET["purple"], sofa=b("sofa"), table=b("table_fancy"),
              chair=b("chair_fancy"), light_in=b("lamp_block"), light_out=b("lantern"), decor=[b("potted_plant"), b("bookshelf")],
              art=b("painting"), bath=b("bathtub"), toilet=b("toilet"), wardrobe=b("wardrobe")),
    ]


def _tiers_frost():
    return [
        _base(found=b("cobblestone"), wall=B.LOG["pine"], corner=B.LOG["pine"], floor=b("dirt"), ceil=B.PLANKS["pine"],
              roof=R["shingle"], roof_st=ST["shingle"], roof_kind="steep", window=0, bed=BED["straw"], chair=b("stool"),
              storage=b("crate"), win_style="small", floors=(1, 1), light_in=b("candle"), wardrobe=b("crate")),
        _base(found=b("cobblestone"), wall=B.PLANKS["pine"], corner=B.LOG["pine"], floor=B.PLANKS["pine"],
              roof=R["shingle"], roof_st=ST["shingle"], roof_kind="steep", window=b("window_frame"), bed=BED["red"],
              chair=b("stool"), win_style="small", floors=(1, 1)),
        _base(found=b("stone_bricks"), wall=B.PLANKS["dark"], corner=B.LOG["dark"], floor=B.PLANKS["pine"], roof=R["slate"],
              roof_st=ST["slate"], roof_kind="steep", window=b("window_frame"), door=B.DOOR["dark"], bed=BED["blue"], floors=(1, 2),
              carpet=B.CARPET["gray"], light_in=b("lantern"), decor=[b("barrel")]),
        _base(found=b("stone_bricks"), wall=b("stone_bricks"), wall2=B.PLANKS["dark"], corner=B.LOG["dark"], floor=B.PLANKS["dark"],
              roof=R["slate"], roof_st=ST["slate"], roof_kind="steep", window=b("window_frame"), door=B.DOOR["dark"],
              bed=BED["white"], floors=(2, 2), carpet=B.CARPET["white"], light_in=b("lantern"), sofa=b("sofa"),
              decor=[b("bookshelf"), b("barrel")], wardrobe=b("wardrobe"), art=b("banner")),
        _base(found=b("stone_bricks"), wall=b("stone_bricks"), wall2=B.LOG["dark"], corner=b("stone_bricks"), trim=b("iron_block"),
              floor=B.PLANKS["dark"], roof=R["slate"], roof_st=ST["slate"], roof_kind="steep", window=b("glass"), door=B.DOOR["iron"],
              bed=BED["white"], floors=(2, 3), carpet=B.CARPET["blue"], light_in=b("lantern"), sofa=b("sofa"),
              table=b("table_fancy"), chair=b("chair_fancy"), decor=[b("bookshelf")], wardrobe=b("wardrobe"), art=b("banner"),
              bath=b("bathtub")),
    ]


def _tiers_verdant():
    return [
        _base(found=B.LOG["jungle"], wall=B.PLANKS["jungle"], corner=B.LOG["jungle"], floor=B.PLANKS["jungle"],
              roof=b("thatch"), roof_st=ST["thatch"], roof_kind="hip", window=0, bed=BED["straw"], chair=b("stool"),
              storage=b("crate"), win_style="small", floors=(1, 1), stilts=True, chimney=False, light_in=b("candle"),
              wardrobe=b("crate")),
        _base(found=B.LOG["jungle"], wall=B.PLANKS["jungle"], corner=B.LOG["jungle"], floor=B.PLANKS["jungle"],
              roof=b("thatch"), roof_st=ST["thatch"], roof_kind="hip", window=0, bed=BED["green"], chair=b("stool"),
              win_style="small", floors=(1, 1), stilts=True, chimney=False, decor=[b("potted_plant")]),
        _base(found=B.LOG["jungle"], wall=b("moss_block"), wall2=B.PLANKS["jungle"], corner=B.LOG["jungle"],
              floor=B.PLANKS["jungle"], roof=b("thatch"), roof_st=ST["thatch"], roof_kind="hip", window=b("window_frame"),
              bed=BED["green"], floors=(1, 2), stilts=True, chimney=False, carpet=B.CARPET["green"], light_in=b("lantern"),
              decor=[b("potted_plant"), b("potted_plant")]),
        _base(found=b("mossy_stone_bricks"), wall=B.PLANKS["jungle"], corner=B.LOG["jungle"], floor=B.PLANKS["jungle"],
              roof=b("thatch"), roof_st=ST["thatch"], roof_kind="hip", window=b("window_frame"), bed=BED["green"], floors=(2, 2),
              stilts=False, chimney=False, carpet=B.CARPET["cyan"], light_in=b("lantern"), decor=[b("potted_plant"), b("bookshelf")],
              wardrobe=b("wardrobe")),
        _base(found=b("mossy_stone_bricks"), wall=b("mossy_stone_bricks"), wall2=B.PLANKS["jungle"], corner=B.LOG["jungle"],
              floor=b("parquet"), roof=R["green"], roof_st=ST["green"], roof_kind="hip", window=b("stained_glass"),
              bed=BED["purple"], floors=(2, 2), chimney=False, carpet=B.CARPET["purple"], light_in=b("lantern"), sofa=b("sofa"),
              decor=[b("potted_plant"), b("bookshelf")], wardrobe=b("wardrobe"), art=b("painting")),
    ]


def _tiers_aurelian():
    return [
        _base(found=b("cobblestone"), wall=P["dirty"], corner=b("cracked_stone_bricks"), floor=b("cobblestone"),
              roof=R["terracotta"], roof_st=ST["terracotta"], roof_kind="hip", window=0, bed=BED["straw"], chair=b("stool"),
              storage=b("crate"), win_style="small", floors=(1, 1), light_in=b("candle"), wardrobe=b("crate")),
        _base(found=b("stone_bricks"), wall=P["cream"], corner=b("stone_bricks"), floor=B.PLANKS["oak"], roof=R["terracotta"],
              roof_st=ST["terracotta"], roof_kind="hip", window=b("window_frame"), bed=BED["red"], floors=(1, 2),
              light_in=b("lantern")),
        _base(found=b("stone_bricks"), wall=P["ochre"], corner=b("stone_bricks"), trim=b("limestone"), floor=b("checker_tiles"),
              roof=R["terracotta"], roof_st=ST["terracotta"], roof_kind="hip", window=b("glass"), bed=BED["blue"], floors=(2, 2),
              carpet=B.CARPET["red"], light_in=b("lantern"), light_out=b("lantern"), decor=[b("potted_plant"), b("bookshelf")]),
        _base(found=b("marble"), wall=P["white"], corner=b("column_marble"), trim=b("marble"), floor=b("marble_tiles"),
              roof=R["red"], roof_st=ST["red"], roof_kind="hip", window=b("glass"), door=B.DOOR["dark"], bed=BED["purple"],
              floors=(2, 3), carpet=B.CARPET["purple"], sofa=b("sofa"), table=b("table_fancy"), chair=b("chair_fancy"),
              light_in=b("lantern"), light_out=b("street_lamp"), win_style="tall", decor=[b("potted_plant"), b("bookshelf"), b("clock")],
              art=b("painting"), bath=b("bathtub"), toilet=b("toilet"), wardrobe=b("wardrobe")),
        _base(found=b("marble"), wall=b("marble"), wall2=P["white"], corner=b("column_marble"), trim=b("gold_block"),
              floor=b("marble_tiles"), roof=R["red"], roof_st=ST["red"], roof_kind="hip", window=b("glass"), door=B.DOOR["dark"],
              bed=BED["purple"], floors=(3, 3), carpet=B.CARPET["purple"], sofa=b("sofa"), table=b("table_fancy"),
              chair=b("chair_fancy"), light_in=b("lamp_block"), light_out=b("street_lamp"), win_style="tall",
              decor=[b("potted_plant"), b("bookshelf"), b("clock"), b("statue")], art=b("painting"), bath=b("bathtub"),
              toilet=b("toilet"), wardrobe=b("wardrobe")),
    ]


def _tiers_meridian():
    return [
        _base(found=C["stained"], wall=C["stained"], wall2=b("rusted_iron"), corner=C["stained"], floor=C["stained"],
              ceil=C["gray"], roof=R["tin"], roof_st=ST["tin"], roof_kind="flat", window=b("glass"), door=B.DOOR["rusty"],
              bed=BED["straw"], chair=b("stool"), storage=b("crate"), stove=b("stove"), toilet=b("toilet"), bath=b("sink"),
              win_style="small", floors=(1, 2), chimney=False, overhang=0, light_in=b("lamp_block"), light_out=b("street_lamp"),
              wardrobe=b("crate"), fence=b("iron_bars"), sink=b("sink")),
        _base(found=C["gray"], wall=C["gray"], corner=C["gray"], floor=b("terrazzo"), ceil=C["gray"], roof=C["gray"],
              roof_st=ST["concrete"], roof_kind="flat", window=b("glass"), door=B.DOOR["iron"], bed=BED["blue"], stove=b("stove"),
              toilet=b("toilet"), bath=b("bathtub"), win_style="pairs", floors=(2, 3), chimney=False, overhang=0, parapet=True,
              light_in=b("lamp_block"), light_out=b("street_lamp"), sofa=b("sofa"), sink=b("sink"), fence=b("iron_bars")),
        _base(found=C["dark"], wall=b("bricks"), wall2=C["white"], corner=C["dark"], trim=C["white"], floor=b("parquet"),
              ceil=C["white"], roof=C["dark"], roof_st=ST["concrete"], roof_kind="flat", window=b("glass"), door=B.DOOR["glass"],
              bed=BED["white"], stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), win_style="band", floors=(2, 3),
              chimney=False, overhang=0, parapet=True, light_in=b("lamp_block"), light_out=b("street_lamp"), sofa=b("sofa"),
              carpet=B.CARPET["gray"], sink=b("sink"), decor=[b("potted_plant"), b("bookshelf"), b("terminal")], fence=b("iron_bars")),
        _base(found=C["white"], wall=C["white"], wall2=b("glass_tinted"), corner=b("steel_beam"), trim=C["dark"],
              floor=b("parquet"), ceil=C["white"], roof=C["white"], roof_st=ST["concrete"], roof_kind="flat", window=b("glass_tinted"),
              door=B.DOOR["glass"], bed=BED["white"], table=b("table_fancy"), chair=b("chair_fancy"), stove=b("stove"),
              toilet=b("toilet"), bath=b("bathtub"), win_style="band", floors=(2, 3), chimney=False, overhang=0, parapet=True,
              light_in=b("lamp_block"), light_out=b("street_lamp"), sofa=b("sofa"), carpet=B.CARPET["white"], sink=b("sink"),
              decor=[b("potted_plant"), b("bookshelf"), b("terminal")], art=b("painting"), wardrobe=b("wardrobe"), fence=b("iron_bars")),
        _base(found=b("polished_granite"), wall=b("glass_tinted"), wall2=C["white"], corner=b("steel_beam"), trim=b("polished_granite"),
              floor=b("marble_tiles"), ceil=C["white"], roof=C["white"], roof_st=ST["concrete"], roof_kind="flat",
              window=b("glass_tinted"), door=B.DOOR["glass"], bed=BED["purple"], table=b("table_fancy"), chair=b("chair_fancy"),
              stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), win_style="band", floors=(3, 3), chimney=False, overhang=0,
              parapet=True, light_in=b("lamp_block"), light_out=b("street_lamp"), sofa=b("sofa"), carpet=B.CARPET["purple"],
              sink=b("sink"), decor=[b("potted_plant"), b("bookshelf"), b("terminal"), b("statue")], art=b("painting"),
              wardrobe=b("wardrobe"), fence=b("iron_bars")),
    ]


def _tiers_ashen():
    t0 = _base(found=b("slag"), wall=b("scrap_heap"), wall2=b("rusted_iron"), corner=b("rusted_iron"), floor=b("ash"),
               ceil=b("metal_plate"), roof=R["tin"], roof_st=ST["tin"], roof_kind="shed", window=0, door=B.DOOR["rusty"],
               bed=BED["straw"], chair=b("stool"), storage=b("crate"), stove=b("brazier"), win_style="small", floors=(1, 1),
               chimney=False, overhang=0, light_in=b("brazier"), light_out=b("brazier"), wardrobe=b("crate"), fence=b("iron_bars"),
               yard=b("ash"), path=b("gravel"), rail=b("iron_bars"))
    t1 = dict(t0, wall=b("rusted_iron"), wall2=b("metal_plate"), floor=b("metal_plate"))
    t2 = dict(t0, wall=b("metal_plate"), wall2=b("rusted_iron"), floor=b("metal_plate"), window=b("metal_grate"), floors=(1, 2),
              bed=BED["red"], light_in=b("lantern"))
    t3 = dict(t2, corner=b("steel_beam"), trim=b("brass_block"), bed=BED["red"], decor=[b("gear_block"), b("barrel")])
    t4 = dict(t3, wall=b("iron_block"), trim=b("gold_block"), bed=BED["purple"], chair=b("throne"), decor=[b("gear_block")])
    return [t0, t1, t2, t3, t4]


def _tiers_stone():
    return [
        _base(found=b("cobblestone"), wall=b("cobblestone"), corner=b("cobblestone"), floor=b("gravel"), ceil=B.PLANKS["pine"],
              roof=R["slate"], roof_st=ST["slate"], window=0, bed=BED["straw"], chair=b("stool"), storage=b("crate"),
              win_style="small", floors=(1, 1), light_in=b("candle"), wardrobe=b("crate")),
        _base(found=b("cobblestone"), wall=b("cobblestone"), wall2=B.PLANKS["pine"], corner=b("stone_bricks"), floor=B.PLANKS["pine"],
              roof=R["slate"], roof_st=ST["slate"], window=b("window_frame"), bed=BED["red"], chair=b("stool"), floors=(1, 2),
              light_in=b("lantern")),
        _base(found=b("stone_bricks"), wall=b("stone_bricks"), corner=b("deepslate"), trim=b("deepslate"), floor=B.PLANKS["pine"],
              roof=R["slate"], roof_st=ST["slate"], window=b("window_frame"), bed=BED["blue"], floors=(2, 2),
              light_in=b("lantern"), carpet=B.CARPET["brown"], decor=[b("barrel")]),
        _base(found=b("deepslate"), wall=b("granite"), corner=b("deepslate"), trim=b("polished_granite"), floor=b("polished_granite"),
              roof=R["slate"], roof_st=ST["slate"], window=b("glass"), door=B.DOOR["iron"], bed=BED["green"], floors=(2, 2),
              light_in=b("lantern"), carpet=B.CARPET["green"], sofa=b("sofa"), decor=[b("bookshelf")], wardrobe=b("wardrobe"),
              art=b("banner")),
        _base(found=b("deepslate"), wall=b("polished_granite"), corner=b("gold_block"), trim=b("gold_block"), floor=b("marble_tiles"),
              roof=R["slate"], roof_st=ST["slate"], window=b("glass"), door=B.DOOR["iron"], bed=BED["purple"], floors=(2, 3),
              light_in=b("lamp_block"), carpet=B.CARPET["purple"], sofa=b("sofa"), table=b("table_fancy"), chair=b("chair_fancy"),
              decor=[b("bookshelf"), b("statue")], wardrobe=b("wardrobe"), art=b("painting"), bath=b("bathtub")),
    ]


def _tiers_neo():
    """The Neon Prefectures: timber machiya with white plaster, paper screens and dark kawara roofs whose corners turn
    up at the eaves; wealthier streets are facade panel, steel-framed glass and curtain walls lit by LED panels."""
    return [
        _base(found=b("cobblestone"), wall=B.PLANKS["pine"], corner=B.LOG["dark"], floor=B.PLANKS["pine"], ceil=B.PLANKS["pine"],
              roof=R["tin"], roof_st=ST["tin"], roof_kind="gable", window=b("paper_screen"), door=B.DOOR["wood"],
              bed=BED["white"], chair=b("stool"), storage=b("crate"), stove=b("stove"), win_style="small", floors=(1, 1),
              wardrobe=b("crate"), light_in=b("paper_lantern"), light_out=b("paper_lantern"), chimney=False,
              decor=[b("potted_plant")], path=b("gravel"), awning=W["blue"]),
        _base(found=b("stone_bricks"), wall=P["white"], wall2=B.PLANKS["dark"], corner=B.LOG["dark"], trim=B.PLANKS["dark"],
              floor=b("tatami"), ceil=B.PLANKS["dark"], roof=R["kawara"], roof_st=ST["kawara"], roof_kind="eave",
              window=b("paper_screen"), door=B.DOOR["wood"], bed=BED["white"], chair=b("stool"), stove=b("stove"),
              win_style="pairs", floors=(1, 2), light_in=b("paper_lantern"), light_out=b("paper_lantern"), chimney=False,
              decor=[b("potted_plant"), b("book_pile")], path=b("gravel"), awning=W["blue"]),
        _base(found=b("stone_bricks"), wall=P["white"], wall2=B.PLANKS["dark"], corner=B.LOG["dark"], trim=B.PLANKS["dark"],
              floor=b("parquet"), ceil=B.PLANKS["dark"], roof=R["kawara"], roof_st=ST["kawara"], roof_kind="eave",
              window=b("steel_window"), door=B.DOOR["wood"], bed=BED["blue"], chair=b("chair"), sofa=b("sofa"),
              stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), sink=b("sink"), win_style="pairs", floors=(2, 2),
              light_in=b("paper_lantern"), light_out=b("street_lamp"), chimney=False, wardrobe=b("wardrobe"),
              decor=[b("potted_plant"), b("bookshelf"), b("clock")], art=b("painting"), path=b("sidewalk"), awning=W["red"]),
        _base(found=C["dark"], wall=b("facade_panel"), wall2=C["white"], corner=b("steel_beam"), trim=C["dark"],
              floor=b("parquet"), ceil=C["white"], roof=C["dark"], roof_st=ST["concrete"], roof_kind="flat", parapet=True,
              overhang=0, window=b("steel_window"), door=B.DOOR["glass"], bed=BED["white"], table=b("table_fancy"),
              chair=b("chair_fancy"), sofa=b("sofa"), stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), sink=b("sink"),
              win_style="band", floors=(2, 3), light_in=b("led_panel"), light_out=b("street_lamp"), chimney=False,
              carpet=B.CARPET["gray"], wardrobe=b("wardrobe"), decor=[b("potted_plant"), b("terminal"), b("bookshelf")],
              art=b("painting"), path=b("sidewalk"), fence=b("iron_bars"), awning=W["white"]),
        _base(found=b("polished_granite"), wall=b("facade_panel"), wall2=C["white"], corner=b("steel_beam"),
              trim=b("polished_granite"), floor=b("marble_tiles"), ceil=C["white"], roof=C["white"], roof_st=ST["concrete"],
              roof_kind="flat", parapet=True, overhang=0, window=b("glass_teal"), door=B.DOOR["glass"], bed=BED["purple"],
              table=b("table_fancy"), chair=b("chair_fancy"), sofa=b("sofa"), stove=b("stove"), toilet=b("toilet"),
              bath=b("bathtub"), sink=b("sink"), win_style="band", floors=(3, 4), light_in=b("led_panel"),
              light_out=b("street_lamp"), chimney=False, carpet=B.CARPET["white"], wardrobe=b("wardrobe"),
              decor=[b("potted_plant"), b("terminal"), b("statue")], art=b("painting"), path=b("sidewalk"), fence=b("iron_bars")),
    ]


def _tiers_elder():
    """The Elder Remnant: halls of weathered ancient brick, jade and gilded trim under green-tiled roofs, lit by the blue
    rune lamps of the lost age; the greatest are marble and jade with gold."""
    return [
        _base(found=b("cobblestone"), wall=b("ancient_bricks"), corner=b("ancient_pillar"), floor=b("ancient_tiles"),
              ceil=B.PLANKS["dark"], roof=R["green"], roof_st=ST["green"], roof_kind="hip", window=b("window_frame"),
              door=B.DOOR["dark"], bed=BED["white"], chair=b("stool"), storage=b("chest"), stove=b("stove"), win_style="small",
              floors=(1, 1), wardrobe=b("chest"), light_in=b("rune_lamp"), light_out=b("lantern"), chimney=False,
              decor=[b("book_pile")], path=b("ancient_tiles")),
        _base(found=b("ancient_bricks"), wall=b("ancient_bricks"), corner=b("ancient_pillar"), trim=b("ancient_trim"),
              floor=b("ancient_tiles"), ceil=B.PLANKS["dark"], roof=R["green"], roof_st=ST["green"], roof_kind="hip",
              window=b("glass_blue"), door=B.DOOR["dark"], bed=BED["blue"], stove=b("stove"), win_style="pairs", floors=(1, 2),
              light_in=b("rune_lamp"), light_out=b("lantern"), chimney=False, decor=[b("book_pile"), b("potted_plant")],
              path=b("ancient_tiles")),
        _base(found=b("ancient_bricks"), wall=b("ancient_bricks"), wall2=b("jade_block"), corner=b("ancient_pillar"),
              trim=b("ancient_trim"), floor=b("ancient_tiles"), ceil=B.PLANKS["dark"], roof=R["green"], roof_st=ST["green"],
              roof_kind="eave", window=b("glass_blue"), door=B.DOOR["dark"], bed=BED["blue"], sofa=b("sofa"), stove=b("stove"),
              floors=(2, 2), carpet=B.CARPET["cyan"], light_in=b("rune_lamp"), light_out=b("lantern"), chimney=False,
              decor=[b("bookshelf"), b("potted_plant"), b("book_pile")], art=b("banner"), wardrobe=b("wardrobe"),
              path=b("ancient_tiles")),
        _base(found=b("ancient_bricks"), wall=b("jade_block"), wall2=b("ancient_bricks"), corner=b("ancient_pillar"),
              trim=b("ancient_trim"), floor=b("marble_tiles"), ceil=B.PLANKS["dark"], roof=R["green"], roof_st=ST["green"],
              roof_kind="eave", window=b("stained_glass"), door=B.DOOR["dark"], bed=BED["purple"], table=b("table_fancy"),
              chair=b("chair_fancy"), sofa=b("sofa"), stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), floors=(2, 3),
              carpet=B.CARPET["blue"], light_in=b("rune_lamp"), light_out=b("lantern"), chimney=False,
              decor=[b("bookshelf"), b("statue"), b("book_pile")], art=b("painting"), wardrobe=b("wardrobe"),
              path=b("ancient_tiles"), win_style="tall"),
        _base(found=b("marble"), wall=b("marble"), wall2=b("jade_block"), corner=b("ancient_pillar"), trim=b("gold_block"),
              floor=b("marble_tiles"), ceil=B.PLANKS["dark"], roof=R["green"], roof_st=ST["green"], roof_kind="dome",
              window=b("stained_glass"), door=B.DOOR["dark"], bed=BED["purple"], table=b("table_fancy"), chair=b("chair_fancy"),
              sofa=b("sofa"), stove=b("stove"), toilet=b("toilet"), bath=b("bathtub"), floors=(2, 3), carpet=B.CARPET["purple"],
              light_in=b("rune_lamp"), light_out=b("lantern"), chimney=False, decor=[b("bookshelf"), b("statue"), b("clock")],
              art=b("painting"), wardrobe=b("wardrobe"), path=b("ancient_tiles"), win_style="tall"),
    ]


TIERS = {
    "hearth": _tiers_hearth(), "iron": _tiers_iron(), "sun": _tiers_sun(), "frost": _tiers_frost(),
    "verdant": _tiers_verdant(), "aurelian": _tiers_aurelian(), "meridian": _tiers_meridian(), "ashen": _tiers_ashen(),
    "stone": _tiers_stone(), "neo": _tiers_neo(), "elder": _tiers_elder(),
}
NOREN = [W["blue"], W["red"], W["white"], W["purple"], W["black"], W["blue"]]

ACCENT_PLASTERS = [P["white"], P["cream"], P["ochre"], P["rose"], P["sky"], P["sage"]]
ACCENT_ROOFS = [R["red"], R["slate"], R["shingle"], R["green"], R["blue"], R["terracotta"]]
ROOF_STAIRS_FOR = {R["red"]: ST["red"], R["slate"]: ST["slate"], R["shingle"]: ST["shingle"], R["green"]: ST["green"],
                   R["blue"]: ST["blue"], R["terracotta"]: ST["terracotta"], R["tin"]: ST["tin"], b("thatch"): ST["thatch"]}
AWNINGS = [W["red"], W["blue"], W["green"], W["yellow"], W["orange"], W["purple"], W["cyan"], W["white"]]
BED_COLORS = [BED["red"], BED["blue"], BED["green"], BED["white"], BED["purple"]]


def _future(p, culture, tier, r):
    """The far future (world option "era": future): white composite and tinted glass on steel frames, LED light, flat
    roofs, a line of neon along the richer facades.  The Prefectures and the Elder Remnant keep their own walls."""
    if culture == "ashen":
        return
    p["window"] = b("glass_tinted") if tier >= 2 else b("glass")
    p["light_in"] = b("led_panel") if tier >= 1 else b("lamp_block")
    p["light_out"] = b("street_lamp")
    p["toilet"] = b("toilet")
    if p["stove"] in (b("fireplace"), b("brazier")):
        p["stove"] = b("stove")
    if p["door"] in (B.DOOR["wood"], B.DOOR["dark"], B.DOOR["rusty"]):
        p["door"] = B.DOOR["glass"] if tier >= 2 else B.DOOR["iron"]
    if culture not in ("neo", "elder") and tier >= 1:
        p["wall"] = r.choice([C["white"], b("facade_panel"), C["white"], C["gray"]] if tier < 3 else
                             [b("glass_tinted"), C["white"], b("facade_panel")])
        p["wall2"] = r.choice([b("glass_tinted"), b("facade_panel"), None]) if tier >= 2 else None
        p["corner"] = b("steel_beam") if tier >= 2 else C["white"]
        p["found"] = C["dark"] if tier < 3 else b("polished_granite")
        p["roof"], p["roof_st"], p["roof_kind"] = C["white"], ST["concrete"], "flat"
        p["chimney"] = False
        p["overhang"] = 0
        p["parapet"] = True
        p["floor"] = b("terrazzo") if tier < 3 else b("marble_tiles")
        p["fence"] = b("iron_bars")
    if tier >= 2 and r.random() < 0.6:
        p["trim"] = B.NEON[r.choice(["cyan", "pink", "blue", "purple", "amber"])]


def palette(culture, tier, variant=0, tech=0.5, era=None):
    """Palette for a culture/tier, varied deterministically by neighbourhood variant (and the world's era, when it has
    one: see sentient/world/options.py; towns without an era get exactly the palettes they always had)."""
    tiers = TIERS.get(culture, TIERS["hearth"])
    tier = max(0, min(4, int(tier)))
    p = dict(tiers[tier])
    r = random.Random(variant * 7919 + tier * 31 + str_hash(culture) % 100003)
    # technology nudges materials organically (no fixed ages): glass windows, lamps, iron doors
    if tech > 0.55 and p["window"] == b("window_frame") and tier >= 2:
        p["window"] = b("glass")
    if tech > 0.7 and p["light_out"] in (b("torch"), b("lantern")) and tier >= 1:
        p["light_out"] = b("street_lamp")
    if tech > 0.75 and p["light_in"] in (b("torch"), b("candle"), b("lantern")) and tier >= 2:
        p["light_in"] = b("lamp_block")
    if tech > 0.6 and p["toilet"] == b("outhouse_seat") and tier >= 2:
        p["toilet"] = b("toilet")
    if tech < 0.3 and p["window"] == b("glass"):
        p["window"] = b("window_frame")
    # neighbourhood variant accents
    if culture in ("hearth", "aurelian") and tier >= 1 and p["wall"] in P.values() and p["wall"] != P["dirty"]:
        p["wall"] = r.choice(ACCENT_PLASTERS)
    if culture in ("hearth", "aurelian", "stone", "frost") and tier >= 2 and r.random() < 0.6:
        roof = r.choice([R["red"], R["slate"], R["shingle"]] if culture != "aurelian" else [R["red"], R["terracotta"]])
        p["roof"] = roof
        p["roof_st"] = ROOF_STAIRS_FOR[roof]
    if culture == "meridian" and tier in (1, 2):
        p["wall"] = r.choice([C["gray"], C["white"], C["beige"], b("bricks"), C["blue"], C["red"]])
    if culture == "sun" and tier >= 2:
        p["awning"] = r.choice(AWNINGS)
    if culture == "neo":
        # lanes of white plaster and dark timber, a few blackened-plank houses, slate where kawara ran short
        if tier in (1, 2):
            p["wall"] = r.choice([P["white"], P["white"], P["cream"], B.PLANKS["dark"], P["white"]])
            if r.random() < 0.15:
                p["roof"], p["roof_st"] = R["slate"], ST["slate"]
        if tier == 3:
            p["wall"] = r.choice([b("facade_panel"), b("facade_panel"), C["white"], C["gray"]])
        p["awning"] = r.choice(NOREN)
    elif culture == "elder":
        if tier in (1, 2) and r.random() < 0.35:
            p["wall2"] = r.choice([b("ancient_glyphs"), b("jade_block"), b("ancient_bricks_mossy")])
    else:
        p["awning"] = r.choice(AWNINGS) if r.random() < 0.7 else p["awning"]
    if tier >= 1 and p["bed"] != BED["straw"] and r.random() < 0.5:
        p["bed"] = r.choice(BED_COLORS)
    if tier >= 2 and p.get("carpet") and r.random() < 0.5:
        p["carpet"] = r.choice(list(B.CARPET.values()))
    if era == "future":
        _future(p, culture, tier, random.Random(variant * 104729 + tier * 7 + 3))
    p["tier"] = tier
    p["culture"] = culture
    p["variant"] = variant
    return p


def all_palette_blocks(culture):
    s = set()
    for p in TIERS.get(culture, []):
        for k, v in p.items():
            if isinstance(v, int) and v > 0:
                s.add(v)
            elif isinstance(v, list):
                s.update(x for x in v if isinstance(x, int))
    return s
