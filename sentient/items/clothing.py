"""Clothing: garments are generated like items, with quality-driven wear.

Slots (7 base + 2 optional):
  face, inner_top, outer_top, inner_bottom, outer_bottom, feet_inner, feet_outer, (hat), (jacket)

Quality runs 1 (new) .. 5 (filthy and ripped).  Every time a garment changes
hands through a trade or a sale it loses one quality level (q + 1, capped
at 5).  The browser composes NPC skins from the garment 'shape' parameters
and draws dirt, stains, fraying and rips proportional to (q - 1).

Garments carry tags for gender ("m", "f", "u"), style/persona weighting,
occupations, cultures, wealth range, warmth, formality and body coverage,
which the self-awareness (shame/modesty) system reads.
"""
import random

from ..core.rng import hash64, clamp

SLOTS = ["face", "inner_top", "outer_top", "inner_bottom", "outer_bottom", "feet_inner", "feet_outer", "hat", "jacket"]
BASE_SLOTS = ["inner_top", "outer_top", "inner_bottom", "outer_bottom", "feet_inner", "feet_outer"]

# body regions used by coverage and the modesty model
REGIONS = ["head", "face", "neck", "chest", "abdomen", "back", "pelvis", "buttocks", "upper_arms", "forearms", "hands",
           "thighs", "shins", "feet"]

PALETTES = {
    "earthy": ["#6a4a2a", "#8a6a3a", "#5a5a3a", "#7a6a5a", "#4a3a2a", "#9a8a6a", "#5a6a4a"],
    "muted": ["#5a6a7a", "#7a7a7a", "#4a4a5a", "#8a8070", "#6a5a5a", "#3a4a3a"],
    "bright": ["#d03030", "#3060d0", "#e0c020", "#30a050", "#e070a0", "#20b0c0", "#f08020", "#9040c0"],
    "pastel": ["#f0b0c0", "#b0d0f0", "#c0f0c0", "#f0e0a0", "#d0b0f0", "#f0d0b0"],
    "dark": ["#1a1a1a", "#2a2a3a", "#3a1a1a", "#1a2a1a", "#2a2a2a", "#3a3a4a"],
    "rich": ["#6a1030", "#102a6a", "#1a4a2a", "#4a1a5a", "#c0a040", "#1a1a1a", "#f0f0f0"],
    "white": ["#f4f4f0", "#e8e4dc", "#f0f0f8"],
    "denim": ["#2a4a7a", "#3a5a8a", "#1a2a4a", "#5a7aa0"],
    "skin_tone": ["#e8c8a8", "#c89878", "#a07050", "#6a4a30"],
    "straw": ["#d8b878", "#c8a868", "#e0c890"],
    "frog": ["#7ac08a", "#6aae78", "#88c898"],
    "fox": ["#f08a3a", "#e8782a"],
    "bunny": ["#f6f2f4", "#f4dce8"],
    "bear": ["#8a6040", "#7a5232"],
}


def G(name, slot, gender, tags, occ=(), cultures=None, wealth=(0, 4), warmth=0.2, formality=0.3, cover=(), pal="muted",
      shape=None, pattern=("solid",), icon=None, ctx=None):
    return {"name": name, "slot": slot, "g": gender, "tags": list(tags), "occ": list(occ), "cult": cultures, "wealth": wealth, "ctx": ctx,
            "warmth": warmth, "formal": formality, "cover": list(cover), "pal": pal, "shape": shape or {}, "pat": list(pattern),
            "icon": icon or {"inner_top": "undershirt", "outer_top": "shirt", "inner_bottom": "underwear",
                             "outer_bottom": "pants", "feet_inner": "socks", "feet_outer": "shoes", "face": "glasses",
                             "hat": "hat", "jacket": "jacket"}[slot]}


TOP = ("chest", "abdomen", "back")
T_SHORT = TOP + ("upper_arms",)
T_LONG = TOP + ("upper_arms", "forearms")
CLOTHES = {
    # --- face -----------------------------------------------------------
    "round_glasses": G("Round Glasses", "face", "u", ["intellectual", "bookish", "quaint"], ("scribe", "librarian", "teacher", "doctor"),
                       shape={"kind": "glasses", "frame": "round"}, pal="dark"),
    "square_glasses": G("Square Glasses", "face", "u", ["modern", "professional", "intellectual"], ("clerk", "executive", "banker"),
                        cultures=("meridian", "iron"), shape={"kind": "glasses", "frame": "square"}, pal="dark"),
    "spectacles": G("Wire Spectacles", "face", "u", ["elderly", "intellectual"], ("jeweler", "tinkerer", "printer"),
                    shape={"kind": "glasses", "frame": "wire"}, pal="rich"),
    "sunglasses": G("Sunglasses", "face", "u", ["cool", "flashy", "sporty"], cultures=("meridian", "sun"), wealth=(1, 4),
                    shape={"kind": "glasses", "frame": "shades"}, pal="dark"),
    "goggles": G("Work Goggles", "face", "u", ["practical", "mechanical"], ("tinkerer", "glassblower", "gunsmith", "blacksmith"),
                 shape={"kind": "goggles"}, pal="earthy"),
    "monocle": G("Monocle", "face", "m", ["aristocratic", "flashy"], ("noble", "banker"), wealth=(3, 4), shape={"kind": "monocle"},
                 pal="rich"),
    "eyepatch": G("Eyepatch", "face", "u", ["rough", "menacing"], ("guard", "thug"), shape={"kind": "eyepatch"}, pal="dark"),
    "face_scarf": G("Face Scarf", "face", "u", ["desert", "secretive"], cultures=("sun", "ashen"), warmth=0.2, cover=("face",),
                    shape={"kind": "scarf"}, pal="earthy"),
    # --- inner top -----------------------------------------------------------
    "undershirt": G("Undershirt", "inner_top", "u", ["plain", "practical"], cover=TOP, shape={"kind": "tank", "neck": "crew"}, pal="white"),
    "tank_undershirt": G("Ribbed Undershirt", "inner_top", "m", ["rough", "practical"], cover=TOP, shape={"kind": "tank", "neck": "scoop"},
                         pal="white"),
    "bra": G("Bra", "inner_top", "f", ["plain", "practical"], cover=("chest",), shape={"kind": "bra", "straps": True},
             pal="pastel"),
    "lace_bra": G("Lace Bra", "inner_top", "f", ["flirtatious", "flashy", "romantic"], wealth=(1, 4), cover=("chest",),
                  shape={"kind": "bra", "straps": True, "lace": True}, pal="rich"),
    "sports_bra": G("Sports Bra", "inner_top", "f", ["sporty", "active", "modern"], cultures=("meridian", "iron", "sun"),
                    cover=("chest", "back"), shape={"kind": "sportsbra"}, pal="bright"),
    "camisole": G("Camisole", "inner_top", "f", ["romantic", "modest", "quaint"], cover=("chest", "abdomen", "back"),
                  shape={"kind": "tank", "neck": "lace"}, pal="pastel"),
    "chemise": G("Linen Chemise", "inner_top", "f", ["traditional", "modest"], cultures=("hearth", "aurelian", "frost", "verdant", "stone"),
                 cover=T_SHORT, shape={"kind": "tee", "sleeve": "short", "neck": "drawstring"}, pal="white"),
    "binding_wrap": G("Chest Wrap", "inner_top", "u", ["practical", "rough"], cultures=("ashen", "sun", "verdant"), cover=("chest",),
                      shape={"kind": "wrap"}, pal="earthy"),
    "thermal_top": G("Thermal Undershirt", "inner_top", "u", ["practical", "outdoorsy"], cultures=("frost", "stone", "iron"),
                     warmth=0.5, cover=T_LONG, shape={"kind": "tee", "sleeve": "long", "neck": "crew"}, pal="muted"),
    # --- outer top -----------------------------------------------------------
    "tshirt": G("T-Shirt", "outer_top", "u", ["casual", "modern", "sporty"], cultures=("meridian", "iron", "sun", "ashen"),
                cover=T_SHORT, shape={"kind": "tee", "sleeve": "short", "neck": "crew", "length": "hip"},
                pattern=("solid", "stripes", "print"), pal="bright"),
    "graphic_tee": G("Band Tee", "outer_top", "u", ["rebellious", "punk", "musical", "casual"], cultures=("meridian", "ashen", "iron"),
                     cover=T_SHORT, shape={"kind": "tee", "sleeve": "short", "neck": "crew", "length": "hip"}, pattern=("print",),
                     pal="dark"),
    "crop_top": G("Crop Top", "outer_top", "f", ["flashy", "sporty", "flirtatious", "trendy"], cultures=("meridian", "sun"),
                  cover=("chest", "back"), shape={"kind": "tee", "sleeve": "short", "neck": "scoop", "length": "crop"}, pal="bright"),
    "tank_top": G("Tank Top", "outer_top", "u", ["sporty", "casual", "rough"], cultures=("meridian", "sun", "ashen", "iron"),
                  cover=TOP, shape={"kind": "tank", "neck": "scoop", "length": "hip"}, pal="bright"),
    "polo": G("Polo Shirt", "outer_top", "u", ["preppy", "sporty", "neat"], cultures=("meridian", "aurelian"), wealth=(2, 4),
              cover=T_SHORT, formality=0.45, shape={"kind": "tee", "sleeve": "short", "neck": "collar", "length": "hip"}, pal="pastel"),
    "button_shirt": G("Button Shirt", "outer_top", "u", ["neat", "professional"], ("clerk", "teacher", "banker", "merchant", "curator",
                                                                                  "cashier"),
                      cover=T_LONG, formality=0.6, shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True},
                      pattern=("solid", "stripes"), pal="white"),
    "dress_shirt": G("Dress Shirt", "outer_top", "m", ["formal", "professional", "aristocratic"], ("executive", "banker", "noble"),
                     wealth=(2, 4), cover=T_LONG, formality=0.85, shape={"kind": "shirt", "sleeve": "long", "neck": "collar",
                                                                          "buttons": True, "tie": True}, pal="white"),
    "blouse": G("Blouse", "outer_top", "f", ["neat", "professional", "romantic"], ("clerk", "teacher", "librarian", "florist", "curator",
                                                                                 "barista"),
                cover=T_LONG, formality=0.6, shape={"kind": "shirt", "sleeve": "long", "neck": "ruffle", "buttons": True}, pal="pastel"),
    "silk_blouse": G("Silk Blouse", "outer_top", "f", ["elegant", "flashy", "professional"], ("executive", "noble", "banker"),
                     wealth=(3, 4), cover=T_LONG, formality=0.8, shape={"kind": "shirt", "sleeve": "long", "neck": "v"}, pal="rich"),
    "plaid_shirt": G("Plaid Work Shirt", "outer_top", "u", ["rustic", "practical", "outdoorsy"],
                     ("farmer", "lumberjack", "carpenter", "hunter", "shepherd", "miner", "explorer"), cover=T_LONG, warmth=0.35,
                     shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True, "rolled": True},
                     pattern=("plaid",), pal="bright"),
    "tunic": G("Tunic", "outer_top", "u", ["traditional", "plain", "practical"], cultures=("hearth", "aurelian", "frost", "stone", "verdant"),
               cover=T_LONG, warmth=0.3, shape={"kind": "tunic", "sleeve": "long", "neck": "laced", "length": "thigh", "belt": True},
               pal="earthy"),
    "peasant_blouse": G("Peasant Blouse", "outer_top", "f", ["rustic", "traditional", "romantic"],
                        ("farmer", "baker", "barkeep", "weaver", "milkmaid", "shepherd"),
                        cultures=("hearth", "aurelian", "verdant", "frost"), cover=T_SHORT,
                        shape={"kind": "shirt", "sleeve": "puff", "neck": "scoop", "length": "waist"}, pal="white"),
    "bodice": G("Laced Bodice", "outer_top", "f", ["traditional", "flirtatious", "rustic"], ("barkeep", "baker"),
                cultures=("hearth", "aurelian", "frost"), cover=("chest", "abdomen", "back"),
                shape={"kind": "corset", "laced": True}, pal="earthy"),
    "sweater": G("Wool Sweater", "outer_top", "u", ["cozy", "casual", "quaint"], cultures=("frost", "hearth", "stone", "meridian", "iron"),
                 cover=T_LONG + ("neck",), warmth=0.7, shape={"kind": "sweater", "sleeve": "long", "neck": "turtle"},
                 pattern=("solid", "knit"), pal="earthy"),
    "hoodie": G("Hoodie", "outer_top", "u", ["casual", "modern", "secretive", "sporty"], cultures=("meridian", "iron", "ashen"),
                cover=T_LONG, warmth=0.55, shape={"kind": "sweater", "sleeve": "long", "neck": "hood", "pocket": True}, pal="muted"),
    "robe": G("Robe", "outer_top", "u", ["spiritual", "humble", "traditional"], ("priest", "scribe", "alchemist"),
              cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, formality=0.5,
              shape={"kind": "robe", "sleeve": "long", "length": "ankle", "hood": True}, pal="earthy"),
    "desert_robe": G("Desert Robe", "outer_top", "u", ["desert", "traditional"], cultures=("sun",),
                     cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), warmth=0.1,
                     shape={"kind": "robe", "sleeve": "long", "length": "ankle"}, pal="white"),
    "sundress": G("Sundress", "outer_top", "f", ["romantic", "casual", "quaint", "cheerful"],
                  cultures=("hearth", "meridian", "sun", "verdant", "aurelian"),
                  cover=("chest", "abdomen", "back", "pelvis", "buttocks", "thighs"),
                  shape={"kind": "dress", "sleeve": "none", "length": "knee", "skirt": "flared"},
                  pattern=("solid", "floral", "dots"), pal="pastel"),
    "work_dress": G("Work Dress", "outer_top", "f", ["practical", "traditional", "humble"], ("farmer", "baker", "weaver", "maid", "cook"),
                    cultures=("hearth", "aurelian", "frost", "stone", "verdant", "iron"),
                    cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), warmth=0.4,
                    shape={"kind": "dress", "sleeve": "long", "length": "ankle", "skirt": "full", "apron": True}, pal="earthy"),
    "gown": G("Evening Gown", "outer_top", "f", ["elegant", "aristocratic", "flashy", "romantic"], ("noble", "executive"), wealth=(3, 4),
              cover=TOP + ("pelvis", "buttocks", "thighs", "shins"), formality=1.0,
              shape={"kind": "dress", "sleeve": "none", "length": "floor", "skirt": "full", "neck": "off_shoulder"}, pal="rich"),
    "cocktail_dress": G("Cocktail Dress", "outer_top", "f", ["flashy", "flirtatious", "elegant", "trendy"], cultures=("meridian", "aurelian", "sun"),
                        wealth=(2, 4), cover=TOP + ("pelvis", "buttocks", "thighs"), formality=0.85,
                        shape={"kind": "dress", "sleeve": "none", "length": "thigh", "skirt": "tight"}, pal="rich"),
    "doublet": G("Doublet", "outer_top", "m", ["aristocratic", "traditional", "neat"], ("noble", "merchant", "musician"),
                 cultures=("aurelian", "hearth"), wealth=(2, 4), cover=T_LONG, formality=0.8, warmth=0.4,
                 shape={"kind": "shirt", "sleeve": "puff", "neck": "high", "buttons": True}, pal="rich"),
    "uniform_shirt": G("Uniform Shirt", "outer_top", "u", ["disciplined", "lawful"], ("guard", "soldier"), cover=T_LONG, formality=0.7,
                       shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True, "insignia": True}, pal="dark"),
    "chainmail": G("Chainmail Shirt", "outer_top", "u", ["martial"], ("guard", "soldier", "armorer"), cultures=("aurelian", "hearth", "frost", "stone"),
                   cover=T_LONG, warmth=0.2, shape={"kind": "mail", "sleeve": "short"}, pal="muted", icon="armor"),
    "lab_coat_top": G("Scrub Top", "outer_top", "u", ["professional", "clean"], ("doctor", "alchemist"), cover=T_SHORT, formality=0.6,
                      shape={"kind": "tee", "sleeve": "short", "neck": "v"}, pal="pastel"),
    "rags_top": G("Ragged Shirt", "outer_top", "u", ["destitute", "rough"], wealth=(0, 0), cover=TOP + ("upper_arms",),
                  shape={"kind": "tee", "sleeve": "short", "neck": "torn", "torn": True}, pal="earthy"),
    "leather_vest": G("Leather Vest", "outer_top", "u", ["rough", "rebellious", "outdoorsy"], cultures=("ashen", "frost", "sun", "iron"),
                      cover=TOP, warmth=0.3, shape={"kind": "vest", "laced": True}, pal="earthy"),
    "waistcoat_shirt": G("Shirt & Waistcoat", "outer_top", "m", ["neat", "professional", "quaint"], ("barkeep", "merchant", "clerk", "printer"),
                         cultures=("iron", "hearth", "aurelian"), wealth=(1, 4), cover=T_LONG, formality=0.65,
                         shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "vest": True}, pal="muted"),
    "fur_tunic": G("Fur-Trimmed Tunic", "outer_top", "u", ["outdoorsy", "rugged", "traditional"], cultures=("frost", "stone"),
                   cover=T_LONG + ("neck",), warmth=0.8, shape={"kind": "tunic", "sleeve": "long", "neck": "fur", "length": "thigh",
                                                                 "belt": True}, pal="earthy"),
    "wrap_top": G("Woven Wrap", "outer_top", "u", ["natural", "spiritual", "bohemian"], cultures=("verdant", "sun"), cover=TOP,
                  shape={"kind": "wrap"}, pattern=("solid", "woven"), pal="earthy"),
    "scrap_harness": G("Scrap Harness", "outer_top", "u", ["menacing", "rough", "punk"], cultures=("ashen",), cover=("chest", "back"),
                       shape={"kind": "harness"}, pal="dark"),
    "athletic_top": G("Athletic Top", "outer_top", "f", ["sporty", "active", "preppy", "trendy"], cultures=("meridian",), wealth=(1, 4),
                      cover=TOP + ("upper_arms",), shape={"kind": "tee", "sleeve": "short", "neck": "scoop", "fit": "tight",
                                                         "length": "waist"}, pal="pastel"),
    "crop_hoodie": G("Cropped Hoodie", "outer_top", "f", ["rebellious", "trendy", "casual"], cultures=("meridian", "iron", "ashen"),
                     cover=("chest", "back", "upper_arms", "forearms"), warmth=0.4,
                     shape={"kind": "sweater", "sleeve": "long", "neck": "hood", "length": "crop"}, pal="dark"),
    "frilly_blouse": G("Frilly Blouse", "outer_top", "f", ["romantic", "modest", "kind", "gentle", "quaint"],
                       cultures=("hearth", "aurelian", "meridian", "verdant"), cover=T_SHORT,
                       shape={"kind": "shirt", "sleeve": "puff", "neck": "ruffle", "length": "waist", "bow": True}, pal="white"),
    "oversized_sweater": G("Oversized Sweater", "outer_top", "f", ["comfortable", "shy", "gentle", "cozy"],
                           cultures=("meridian", "frost", "hearth", "iron"), cover=T_LONG + ("pelvis",), warmth=0.75,
                           shape={"kind": "sweater", "sleeve": "long", "neck": "crew", "length": "hip"}, pattern=("solid", "knit"),
                           pal="pastel"),
    "off_shoulder_top": G("Off-Shoulder Top", "outer_top", "f", ["romantic", "outgoing", "modern"], cultures=("meridian", "sun", "aurelian"),
                          cover=("chest", "abdomen", "back", "forearms"), shape={"kind": "shirt", "sleeve": "long", "neck": "off_shoulder",
                                                                                  "length": "waist"}, pal="dark"),
    # --- inner bottom --------------------------------------------------------
    "briefs": G("Briefs", "inner_bottom", "m", ["plain", "practical"], cover=("pelvis", "buttocks"), shape={"kind": "briefs"}, pal="white"),
    "boxers": G("Boxers", "inner_bottom", "m", ["casual", "plain"], cover=("pelvis", "buttocks"), shape={"kind": "boxers"},
                pattern=("solid", "stripes", "plaid"), pal="muted"),
    "panties": G("Panties", "inner_bottom", "f", ["plain", "practical"], cover=("pelvis", "buttocks"), shape={"kind": "panties"},
                 pal="pastel"),
    "lace_panties": G("Lace Panties", "inner_bottom", "f", ["flirtatious", "flashy", "romantic"], wealth=(1, 4), cover=("pelvis", "buttocks"),
                      shape={"kind": "panties", "lace": True}, pal="rich"),
    "loincloth": G("Loincloth", "inner_bottom", "u", ["traditional", "rough"], cultures=("ashen", "verdant", "sun"), cover=("pelvis",),
                   shape={"kind": "loincloth"}, pal="earthy"),
    "bloomers": G("Bloomers", "inner_bottom", "f", ["traditional", "modest"], cultures=("hearth", "aurelian", "frost", "stone"),
                  cover=("pelvis", "buttocks", "thighs"), shape={"kind": "boxers", "long": True}, pal="white"),
    "swim_bottoms": G("Swim Bottoms", "inner_bottom", "u", ["sporty", "beach", "flashy"], cultures=("meridian", "sun"),
                      cover=("pelvis", "buttocks"), shape={"kind": "panties", "swim": True}, pal="bright", ctx="swim"),
    # --- outer bottom --------------------------------------------------------
    "jeans": G("Jeans", "outer_bottom", "u", ["casual", "modern", "rugged"], cultures=("meridian", "iron", "ashen", "sun"),
               cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, shape={"kind": "pants", "length": "full", "fit": "regular",
                                                                                   "seams": True}, pal="denim"),
    "skinny_jeans": G("Skinny Jeans", "outer_bottom", "u", ["trendy", "modern", "flashy"], cultures=("meridian",),
                      cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, shape={"kind": "pants", "length": "full", "fit": "tight"},
                      pal="denim"),
    "yoga_pants": G("Yoga Pants", "outer_bottom", "f", ["preppy", "sporty", "trendy", "active"], cultures=("meridian", "sun"), wealth=(1, 4),
                    cover=("pelvis", "buttocks", "thighs", "shins"), shape={"kind": "pants", "length": "full", "fit": "skin",
                                                                            "flare": True}, pal="dark"),
    "leggings": G("Leggings", "outer_bottom", "f", ["sporty", "casual", "trendy"], cultures=("meridian", "iron"),
                  cover=("pelvis", "buttocks", "thighs", "shins"), shape={"kind": "pants", "length": "full", "fit": "skin"}, pal="dark"),
    "slacks": G("Slacks", "outer_bottom", "u", ["professional", "neat"], ("clerk", "teacher", "banker", "merchant"),
                cover=("pelvis", "buttocks", "thighs", "shins"), formality=0.65, shape={"kind": "pants", "length": "full", "fit": "regular",
                                                                                        "crease": True}, pal="muted"),
    "suit_trousers": G("Suit Trousers", "outer_bottom", "m", ["formal", "professional", "aristocratic"], ("executive", "banker", "noble"),
                       wealth=(2, 4), cover=("pelvis", "buttocks", "thighs", "shins"), formality=0.9,
                       shape={"kind": "pants", "length": "full", "fit": "regular", "crease": True}, pal="dark"),
    "pencil_skirt": G("Pencil Skirt", "outer_bottom", "f", ["professional", "elegant"], ("executive", "clerk", "banker", "teacher"),
                      wealth=(1, 4), cover=("pelvis", "buttocks", "thighs"), formality=0.8, shape={"kind": "skirt", "length": "knee", "fit": "tight"},
                      pal="dark"),
    "long_skirt": G("Long Skirt", "outer_bottom", "f", ["modest", "traditional", "quaint"], cultures=("hearth", "aurelian", "frost", "stone", "verdant", "sun"),
                    cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.3, shape={"kind": "skirt", "length": "ankle", "fit": "full"},
                    pal="earthy"),
    "mini_skirt": G("Mini Skirt", "outer_bottom", "f", ["flashy", "flirtatious", "trendy", "rebellious"], cultures=("meridian", "ashen"),
                    cover=("pelvis", "buttocks"), shape={"kind": "skirt", "length": "mini", "fit": "tight"}, pattern=("solid", "plaid"),
                    pal="bright"),
    "pleated_skirt": G("Pleated Skirt", "outer_bottom", "f", ["preppy", "neat", "quaint"], cultures=("meridian", "aurelian", "hearth"),
                       cover=("pelvis", "buttocks", "thighs"), shape={"kind": "skirt", "length": "knee", "fit": "pleated"},
                       pattern=("solid", "plaid"), pal="muted"),
    "shorts": G("Shorts", "outer_bottom", "u", ["casual", "sporty", "beach"], cultures=("meridian", "sun", "verdant"),
                cover=("pelvis", "buttocks", "thighs"), shape={"kind": "pants", "length": "short", "fit": "regular"}, pal="bright"),
    "denim_shorts": G("Denim Shorts", "outer_bottom", "f", ["casual", "flirtatious", "rustic"], cultures=("meridian", "sun", "iron"),
                      cover=("pelvis", "buttocks"), shape={"kind": "pants", "length": "hot", "fit": "tight", "frayed": True}, pal="denim"),
    "overalls": G("Overalls", "outer_bottom", "u", ["rustic", "practical", "outdoorsy"], ("farmer", "carpenter", "miner", "mason", "tinkerer"),
                  cover=("pelvis", "buttocks", "thighs", "shins", "chest", "abdomen"), warmth=0.4,
                  shape={"kind": "overalls", "length": "full", "bib": True, "straps": True}, pal="denim"),
    "work_trousers": G("Work Trousers", "outer_bottom", "u", ["practical", "rough", "outdoorsy"],
                       ("blacksmith", "lumberjack", "miner", "mason", "builder", "tanner", "fisher", "hunter", "explorer"),
                       cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, shape={"kind": "pants", "length": "full", "fit": "loose",
                                                                                           "patches": True}, pal="earthy"),
    "breeches": G("Breeches", "outer_bottom", "m", ["traditional", "aristocratic"], cultures=("aurelian", "hearth"),
                  cover=("pelvis", "buttocks", "thighs"), formality=0.6, shape={"kind": "pants", "length": "knee", "fit": "regular"}, pal="rich"),
    "kilt": G("Kilt", "outer_bottom", "m", ["traditional", "proud"], cultures=("frost", "stone"), cover=("pelvis", "buttocks", "thighs"),
              warmth=0.3, shape={"kind": "skirt", "length": "knee", "fit": "pleated"}, pattern=("plaid",), pal="rich"),
    "wrap_skirt": G("Wrap Skirt", "outer_bottom", "f", ["natural", "bohemian", "spiritual"], cultures=("verdant", "sun"),
                    cover=("pelvis", "buttocks", "thighs"), shape={"kind": "skirt", "length": "knee", "fit": "wrap"}, pattern=("woven", "solid"),
                    pal="earthy"),
    "rags_bottom": G("Ragged Trousers", "outer_bottom", "u", ["destitute", "rough"], wealth=(0, 0), cover=("pelvis", "buttocks", "thighs"),
                     shape={"kind": "pants", "length": "capri", "fit": "loose", "torn": True}, pal="earthy"),
    "fur_leggings": G("Fur Leggings", "outer_bottom", "u", ["outdoorsy", "rugged"], cultures=("frost", "stone"),
                      cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.8, shape={"kind": "pants", "length": "full", "fit": "loose",
                                                                                          "fur": True}, pal="earthy"),
    "uniform_trousers": G("Uniform Trousers", "outer_bottom", "u", ["disciplined", "lawful"], ("guard", "soldier"),
                          cover=("pelvis", "buttocks", "thighs", "shins"), formality=0.7, shape={"kind": "pants", "length": "full",
                                                                                                 "stripe": True}, pal="dark"),
    "pleated_mini": G("Pleated Mini Skirt", "outer_bottom", "f", ["rebellious", "outgoing", "trendy"], cultures=("meridian", "aurelian", "iron"),
                      cover=("pelvis", "buttocks", "thighs"), shape={"kind": "skirt", "length": "mini", "fit": "pleated"},
                      pattern=("solid", "plaid"), pal="dark"),
    # --- feet inner -----------------------------------------------------------
    "socks": G("Socks", "feet_inner", "u", ["plain"], cover=("feet",), shape={"kind": "socks", "height": "ankle"}, pal="white"),
    "wool_socks": G("Wool Socks", "feet_inner", "u", ["cozy", "rustic", "outdoorsy"], cover=("feet", "shins"), warmth=0.4,
                    shape={"kind": "socks", "height": "calf"}, pattern=("solid", "knit"), pal="earthy"),
    "stockings": G("Stockings", "feet_inner", "f", ["elegant", "flirtatious", "aristocratic"], wealth=(1, 4), cover=("feet", "shins", "thighs"),
                   shape={"kind": "socks", "height": "thigh", "sheer": True}, pal="dark"),
    "tights": G("Tights", "feet_inner", "f", ["neat", "professional", "trendy"], cover=("feet", "shins", "thighs"), warmth=0.2,
                shape={"kind": "socks", "height": "thigh"}, pal="dark"),
    "knee_socks": G("Knee Socks", "feet_inner", "f", ["preppy", "quaint", "sporty"], cultures=("meridian", "aurelian", "hearth"),
                    cover=("feet", "shins"), shape={"kind": "socks", "height": "knee", "stripe": True}, pal="white"),
    "foot_wraps": G("Foot Wraps", "feet_inner", "u", ["destitute", "rough", "traditional"], cultures=("ashen", "sun", "verdant"),
                    cover=("feet",), shape={"kind": "wraps"}, pal="earthy"),
    "thigh_highs": G("Thigh-High Socks", "feet_inner", "f", ["rebellious", "trendy", "impulsive"],
                     cultures=("meridian", "aurelian"), cover=("feet", "shins", "thighs"), warmth=0.3,
                     shape={"kind": "socks", "height": "thigh", "band": True}, pal="dark"),
    # --- feet outer -----------------------------------------------------------
    "work_boots": G("Work Boots", "feet_outer", "u", ["practical", "rugged", "outdoorsy"],
                    ("farmer", "blacksmith", "miner", "lumberjack", "builder", "mason", "hunter", "fisher", "guard", "explorer"),
                    cover=("feet",), warmth=0.4, shape={"kind": "boots", "height": "ankle", "laces": True}, pal="earthy"),
    "riding_boots": G("Riding Boots", "feet_outer", "u", ["aristocratic", "outdoorsy", "elegant"], ("noble", "animal_trainer"),
                      wealth=(2, 4), cover=("feet", "shins"), warmth=0.4, shape={"kind": "boots", "height": "knee"}, pal="dark"),
    "sneakers": G("Sneakers", "feet_outer", "u", ["sporty", "casual", "modern"], cultures=("meridian", "iron", "ashen"), cover=("feet",),
                  shape={"kind": "shoes", "style": "sneaker"}, pal="bright"),
    "loafers": G("Loafers", "feet_outer", "u", ["neat", "preppy", "professional"], ("clerk", "banker", "teacher", "merchant"),
                 wealth=(1, 4), cover=("feet",), formality=0.7, shape={"kind": "shoes", "style": "loafer"}, pal="earthy"),
    "oxfords": G("Oxford Shoes", "feet_outer", "m", ["formal", "aristocratic", "professional"], ("executive", "banker", "noble"),
                 wealth=(2, 4), cover=("feet",), formality=0.95, shape={"kind": "shoes", "style": "oxford", "shine": True}, pal="dark"),
    "heels": G("Heels", "feet_outer", "f", ["elegant", "flashy", "flirtatious"], ("executive", "noble"), wealth=(2, 4), cover=("feet",),
               formality=0.9, shape={"kind": "shoes", "style": "heel"}, pal="rich"),
    "flats": G("Flats", "feet_outer", "f", ["neat", "casual", "quaint"], cover=("feet",), shape={"kind": "shoes", "style": "flat"}, pal="pastel"),
    "sandals": G("Sandals", "feet_outer", "u", ["casual", "beach", "spiritual", "bohemian"], cultures=("sun", "verdant", "meridian", "aurelian"),
                 cover=("feet",), shape={"kind": "sandals"}, pal="earthy"),
    "clogs": G("Wooden Clogs", "feet_outer", "u", ["rustic", "traditional", "quaint"], ("farmer", "baker", "cheesemaker"),
               cultures=("hearth",), cover=("feet",), shape={"kind": "shoes", "style": "clog"}, pal="earthy"),
    "fur_boots": G("Fur Boots", "feet_outer", "u", ["outdoorsy", "rugged"], cultures=("frost", "stone"), cover=("feet", "shins"), warmth=0.9,
                   shape={"kind": "boots", "height": "calf", "fur": True}, pal="earthy"),
    "combat_boots": G("Combat Boots", "feet_outer", "u", ["menacing", "rebellious", "disciplined", "punk"], ("guard", "soldier", "thug"),
                      cultures=("ashen", "iron", "meridian"), cover=("feet", "shins"), shape={"kind": "boots", "height": "mid", "laces": True},
                      pal="dark"),
    "worn_shoes": G("Worn Shoes", "feet_outer", "u", ["destitute", "plain"], wealth=(0, 1), cover=("feet",),
                    shape={"kind": "shoes", "style": "plain", "holes": True}, pal="earthy"),
    "high_tops": G("High-Top Sneakers", "feet_outer", "u", ["rebellious", "casual", "sporty", "impulsive"], cultures=("meridian", "iron", "ashen"),
                   cover=("feet",), shape={"kind": "shoes", "style": "sneaker", "high": True}, pal="dark"),
    # --- hats (optional 8th slot) ---------------------------------------------------
    "straw_hat": G("Straw Hat", "hat", "u", ["rustic", "outdoorsy", "cheerful"], ("farmer", "shepherd", "beekeeper", "florist"),
                   shape={"kind": "hat", "style": "straw", "brim": 3}, pal="earthy", icon="hat"),
    "flat_cap": G("Flat Cap", "hat", "m", ["working", "quaint", "rough"], ("miner", "laborer", "printer", "tinkerer"),
                  cultures=("iron", "hearth"), shape={"kind": "hat", "style": "cap"}, pal="muted"),
    "top_hat": G("Top Hat", "hat", "m", ["aristocratic", "flashy", "formal"], ("noble", "banker", "executive"), wealth=(3, 4),
                 cultures=("aurelian", "iron", "hearth"), formality=1.0, shape={"kind": "hat", "style": "top"}, pal="dark"),
    "sun_hat": G("Sun Hat", "hat", "f", ["elegant", "romantic", "beach"], wealth=(1, 4), shape={"kind": "hat", "style": "wide"}, pal="pastel"),
    "beanie": G("Beanie", "hat", "u", ["casual", "cozy", "rebellious"], cultures=("meridian", "iron", "frost", "ashen"), warmth=0.5,
                shape={"kind": "hat", "style": "beanie"}, pal="bright"),
    "baseball_cap": G("Baseball Cap", "hat", "u", ["sporty", "casual", "modern"], cultures=("meridian",), shape={"kind": "hat", "style": "baseball"},
                      pal="bright"),
    "fur_hat": G("Fur Hat", "hat", "u", ["outdoorsy", "rugged"], cultures=("frost", "stone"), warmth=0.9, shape={"kind": "hat", "style": "fur"},
                 pal="earthy"),
    "helmet": G("Iron Helmet", "hat", "u", ["martial", "disciplined"], ("guard", "soldier"), cultures=("aurelian", "hearth", "frost", "stone"),
                shape={"kind": "hat", "style": "helmet"}, pal="muted", icon="helmet"),
    "chef_hat": G("Chef's Toque", "hat", "u", ["professional", "clean"], ("cook", "baker", "noodle_chef"), shape={"kind": "hat", "style": "toque"}, pal="white"),
    "hood": G("Hood", "hat", "u", ["secretive", "humble", "spiritual"], ("priest", "hunter", "explorer"), shape={"kind": "hat", "style": "hood"}, pal="earthy"),
    "headscarf": G("Headscarf", "hat", "f", ["traditional", "modest", "rustic"], cultures=("hearth", "sun", "verdant", "frost"),
                   shape={"kind": "hat", "style": "scarf"}, pattern=("solid", "floral"), pal="bright"),
    "crown_circlet": G("Circlet", "hat", "u", ["aristocratic", "regal"], ("noble",), wealth=(4, 4), formality=1.0,
                       shape={"kind": "hat", "style": "circlet"}, pal="rich"),
    "hard_hat": G("Hard Hat", "hat", "u", ["practical", "working"], ("builder", "miner"), cultures=("meridian", "iron"),
                  shape={"kind": "hat", "style": "hardhat"}, pal="bright"),
    "boater": G("Boater Hat", "hat", "u", ["refined", "romantic", "traditional", "elegant"], cultures=("aurelian", "hearth", "meridian"),
                wealth=(1, 4), shape={"kind": "hat", "style": "boater"}, pal="straw"),
    "frog_hood": G("Frog Hood", "hat", "u", ["funny", "outgoing", "playful"], cultures=("meridian", "verdant", "hearth"), warmth=0.5,
                   shape={"kind": "hat", "style": "animal_hood", "animal": "frog"}, pal="frog"),
    "fox_hood": G("Fox Hood", "hat", "u", ["funny", "outgoing", "playful"], cultures=("meridian", "frost", "hearth"), warmth=0.5,
                  shape={"kind": "hat", "style": "animal_hood", "animal": "fox"}, pal="fox"),
    "bunny_hood": G("Bunny Hood", "hat", "f", ["gentle", "shy", "playful"], cultures=("meridian", "aurelian", "hearth"), warmth=0.5,
                    shape={"kind": "hat", "style": "animal_hood", "animal": "bunny"}, pal="bunny"),
    "bear_hood": G("Bear Hood", "hat", "u", ["comfortable", "funny", "playful"], cultures=("meridian", "frost", "stone"), warmth=0.6,
                   shape={"kind": "hat", "style": "animal_hood", "animal": "bear"}, pal="bear"),
    # --- jackets (optional layer over the outer top) ----------------------------------
    "suit_jacket": G("Suit Jacket", "jacket", "m", ["formal", "professional", "aristocratic"], ("executive", "banker", "noble"), wealth=(2, 4),
                     cover=T_LONG, warmth=0.4, formality=1.0, shape={"kind": "jacket", "style": "suit", "lapels": True}, pal="dark"),
    "blazer": G("Blazer", "jacket", "f", ["professional", "elegant", "preppy"], ("executive", "banker", "clerk", "teacher"), wealth=(2, 4),
                cover=T_LONG, warmth=0.35, formality=0.85, shape={"kind": "jacket", "style": "blazer", "lapels": True}, pal="rich"),
    "lab_coat": G("Lab Coat", "jacket", "u", ["professional", "intellectual", "clean"], ("doctor", "alchemist", "scholar"),
                  cover=T_LONG + ("thighs",), formality=0.6, shape={"kind": "coat", "length": "knee"}, pal="white"),
    "leather_jacket": G("Leather Jacket", "jacket", "u", ["rebellious", "cool", "punk", "menacing"], cultures=("meridian", "ashen", "iron"),
                        cover=T_LONG, warmth=0.5, shape={"kind": "jacket", "style": "biker", "zip": True}, pal="dark"),
    "apron": G("Work Apron", "jacket", "u", ["practical", "working"], ("blacksmith", "baker", "butcher", "tanner", "cook", "potter",
                                                                     "glassblower", "brewer", "barkeep", "cheesemaker", "barista",
                                                                     "noodle_chef"),
               cover=("chest", "abdomen", "thighs"), shape={"kind": "apron"}, pal="earthy"),
    "wool_coat": G("Wool Coat", "jacket", "u", ["cozy", "neat", "outdoorsy"], cultures=("frost", "hearth", "iron", "stone", "aurelian", "meridian"),
                   cover=T_LONG + ("thighs",), warmth=0.85, shape={"kind": "coat", "length": "knee", "buttons": True}, pal="earthy"),
    "fur_cloak": G("Fur Cloak", "jacket", "u", ["rugged", "regal", "outdoorsy"], cultures=("frost", "stone"), wealth=(1, 4),
                   cover=("back", "upper_arms", "neck"), warmth=1.0, shape={"kind": "cloak", "fur": True}, pal="earthy"),
    "trench_coat": G("Trench Coat", "jacket", "u", ["secretive", "professional", "cool"], cultures=("meridian", "iron"), wealth=(1, 4),
                     cover=T_LONG + ("thighs", "shins"), warmth=0.6, shape={"kind": "coat", "length": "shin", "belt": True}, pal="earthy"),
    "denim_jacket": G("Denim Jacket", "jacket", "u", ["casual", "rebellious", "rustic"], cultures=("meridian", "iron"), cover=T_LONG,
                      warmth=0.4, shape={"kind": "jacket", "style": "denim"}, pal="denim"),
    "guard_tabard": G("Guard Tabard", "jacket", "u", ["lawful", "disciplined", "martial"], ("guard", "soldier"),
                      cover=("chest", "abdomen", "back"), shape={"kind": "tabard", "insignia": True}, pal="rich"),
    "cardigan": G("Cardigan", "jacket", "f", ["cozy", "quaint", "bookish", "modest"], ("librarian", "teacher", "scribe"), cover=T_LONG,
                  warmth=0.45, shape={"kind": "jacket", "style": "cardigan", "buttons": True}, pal="pastel"),
    "raincoat": G("Raincoat", "jacket", "u", ["practical", "outdoorsy"], cultures=("meridian", "hearth", "iron", "frost"), cover=T_LONG + ("thighs",),
                  warmth=0.3, shape={"kind": "coat", "length": "thigh", "hood": True}, pal="bright"),
    "noble_mantle": G("Noble Mantle", "jacket", "u", ["aristocratic", "regal", "flashy"], ("noble",), wealth=(4, 4), cover=("back", "upper_arms"),
                      warmth=0.6, formality=1.0, shape={"kind": "cloak", "trim": True}, pal="rich"),
    # --- work wear: each trade recognisable at a glance -------------------------------------------
    "chef_whites": G("Chef's Whites", "outer_top", "u", ["professional", "clean"], ("cook", "baker"), cover=T_LONG, formality=0.6,
                     shape={"kind": "shirt", "sleeve": "long", "neck": "high", "buttons": True}, pal="white"),
    "striped_apron": G("Butcher's Apron", "jacket", "u", ["practical", "working"], ("butcher", "fishmonger", "cheesemaker"),
                       cover=("chest", "abdomen", "thighs"), shape={"kind": "apron"}, pattern=("stripes",), pal="white"),
    "smith_apron": G("Leather Smithing Apron", "jacket", "u", ["practical", "working", "rugged"], ("blacksmith", "armorer", "gunsmith", "glassblower"),
                     cover=("chest", "abdomen", "thighs"), shape={"kind": "apron", "mat": "leather"}, pal="earthy"),
    "nurse_dress": G("Nurse's Dress", "outer_top", "f", ["professional", "clean", "kind"], ("doctor",), cover=T_SHORT + ("pelvis", "buttocks", "thighs"),
                     formality=0.6, shape={"kind": "dress", "sleeve": "short", "length": "knee", "skirt": "straight", "apron": True},
                     pal="white"),
    "scrubs": G("Surgical Scrubs", "outer_top", "u", ["professional", "clean"], ("doctor",), cover=T_SHORT, formality=0.55,
                shape={"kind": "tee", "sleeve": "short", "neck": "v"}, pal="pastel"),
    "breastplate": G("Steel Breastplate", "outer_top", "u", ["martial", "disciplined", "lawful"], ("guard", "soldier"),
                     cultures=("aurelian", "hearth", "iron", "stone"), cover=TOP, warmth=0.2, formality=0.7,
                     shape={"kind": "vest", "mat": "metal"}, pal="muted", icon="armor"),
    "eyeshade_visor": G("Green Eyeshade", "hat", "u", ["professional", "bookish"], ("clerk", "banker", "printer", "scribe"),
                        shape={"kind": "hat", "style": "cap"}, pal="frog"),
    "cassock": G("Cassock", "outer_top", "u", ["spiritual", "humble", "traditional", "disciplined"], ("priest",),
                 cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), formality=0.8,
                 shape={"kind": "robe", "sleeve": "long", "length": "ankle", "buttons": True}, pal="dark"),
    "maid_dress": G("Housekeeper's Dress", "outer_top", "f", ["neat", "practical", "humble"], ("maid", "cook"),
                    cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), formality=0.5,
                    shape={"kind": "dress", "sleeve": "long", "length": "shin", "skirt": "full", "apron": True}, pal="dark"),
    "hi_vis_vest": G("High-Visibility Vest", "jacket", "u", ["practical", "working"], ("builder", "laborer", "mason"),
                     cultures=("meridian", "iron"), cover=("chest", "abdomen", "back"), shape={"kind": "tabard"}, pal="bright"),
    "farm_smock": G("Farm Smock", "outer_top", "u", ["rustic", "practical", "humble"], ("farmer", "shepherd", "florist", "beekeeper", "milkmaid"),
                    cultures=("hearth", "verdant", "aurelian", "stone"), cover=T_LONG + ("pelvis", "thighs"), warmth=0.4,
                    shape={"kind": "tunic", "sleeve": "long", "length": "thigh"}, pal="earthy"),
    "sou_wester": G("Sou'wester", "hat", "u", ["practical", "outdoorsy"], ("fisher",), shape={"kind": "hat", "style": "wide"}, pal="bright"),
    "miner_lamp_helmet": G("Miner's Lamp Helmet", "hat", "u", ["practical", "working"], ("miner",), shape={"kind": "hat", "style": "hardhat"},
                           pal="muted"),
    "tweed_jacket": G("Tweed Jacket", "jacket", "u", ["bookish", "intellectual", "quaint", "professional"], ("teacher", "librarian", "scholar", "scribe"),
                      cultures=("hearth", "iron", "aurelian", "meridian"), wealth=(1, 4), cover=T_LONG, warmth=0.5, formality=0.7,
                      shape={"kind": "jacket", "style": "suit", "lapels": True}, pattern=("woven",), pal="earthy"),
    "barkeep_vest": G("Bartender's Waistcoat", "outer_top", "u", ["neat", "professional", "cheerful"], ("barkeep", "brewer"),
                      cover=T_LONG, formality=0.6, shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "vest": True}, pal="dark"),
    # --- grown-up fashion (everyday, office and evening wear for adults) ------------------------------
    "pantsuit_blazer": G("Tailored Blazer", "jacket", "f", ["professional", "elegant", "formal", "modern"], ("executive", "banker", "merchant"),
                         cultures=("meridian", "iron", "aurelian"), wealth=(2, 4), cover=T_LONG, warmth=0.4, formality=0.95,
                         shape={"kind": "jacket", "style": "blazer", "lapels": True}, pal="dark"),
    "wide_trousers": G("Wide-Leg Trousers", "outer_bottom", "f", ["elegant", "professional", "modern"], ("executive", "banker", "merchant"),
                       cultures=("meridian", "iron", "aurelian"), wealth=(2, 4), cover=("pelvis", "buttocks", "thighs", "shins"), formality=0.85,
                       shape={"kind": "pants", "fit": "wide", "length": "ankle"}, pal="dark"),
    "turtleneck": G("Turtleneck", "outer_top", "u", ["elegant", "intellectual", "modern", "cool"], cultures=("meridian", "iron", "frost"),
                    wealth=(1, 4), cover=T_LONG + ("neck",), warmth=0.6, formality=0.65,
                    shape={"kind": "sweater", "sleeve": "long", "neck": "turtle"}, pal="dark"),
    "wrap_dress": G("Wrap Dress", "outer_top", "f", ["elegant", "romantic", "modern", "trendy"], cultures=("meridian", "aurelian", "sun", "verdant"),
                    wealth=(1, 4), cover=T_SHORT + ("pelvis", "buttocks", "thighs"), formality=0.7,
                    shape={"kind": "dress", "sleeve": "short", "length": "knee", "skirt": "flared", "neck": "v"},
                    pattern=("solid", "floral", "dots"), pal="rich"),
    "evening_suit": G("Evening Suit Jacket", "jacket", "m", ["formal", "elegant", "aristocratic", "flashy"], ("noble", "executive", "musician"),
                      wealth=(3, 4), cover=T_LONG, warmth=0.4, formality=1.0, shape={"kind": "jacket", "style": "suit", "lapels": True},
                      pal="dark"),
    "pea_coat": G("Pea Coat", "jacket", "u", ["neat", "cool", "outdoorsy", "modern"], cultures=("meridian", "iron", "frost", "hearth"), wealth=(1, 4),
                  cover=T_LONG + ("thighs",), warmth=0.8, shape={"kind": "coat", "length": "thigh", "buttons": True}, pal="dark"),
    "leather_trousers": G("Leather Trousers", "outer_bottom", "u", ["rebellious", "cool", "punk"], cultures=("meridian", "ashen", "iron"),
                          wealth=(1, 4), cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4,
                          shape={"kind": "pants", "fit": "slim", "length": "ankle", "mat": "leather"}, pal="dark"),
    "ankle_boots": G("Ankle Boots", "feet_outer", "u", ["trendy", "elegant", "cool", "modern"], cultures=("meridian", "iron", "aurelian"),
                     wealth=(1, 4), cover=("feet",), shape={"kind": "boots", "height": "ankle"}, pal="dark"),
    "fedora": G("Fedora", "hat", "u", ["cool", "secretive", "elegant"], cultures=("meridian", "iron"), wealth=(1, 4), formality=0.7,
                shape={"kind": "hat", "style": "boater"}, pal="dark"),
    "beret": G("Beret", "hat", "u", ["creative", "bohemian", "intellectual", "romantic"], cultures=("meridian", "aurelian", "hearth"),
               shape={"kind": "hat", "style": "beanie"}, pal="rich"),
    "pleated_trousers": G("Pleated Trousers", "outer_bottom", "m", ["neat", "professional", "elegant"], ("executive", "banker", "clerk", "merchant"),
                          wealth=(1, 4), cover=("pelvis", "buttocks", "thighs", "shins"), formality=0.8,
                          shape={"kind": "pants", "fit": "regular", "length": "ankle"}, pal="muted"),
    # --- nightwear: what people change into for bed ---------------------------------------------------
    "pajama_top": G("Pyjama Top", "outer_top", "u", ["cozy", "casual"], cover=T_LONG, warmth=0.35, formality=0.0,
                    shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True}, pattern=("solid", "stripes", "dots"),
                    pal="pastel", ctx="sleep"),
    "pajama_bottoms": G("Pyjama Trousers", "outer_bottom", "u", ["cozy", "casual"], cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.3,
                        formality=0.0, shape={"kind": "pants", "fit": "loose", "length": "ankle"}, pattern=("solid", "stripes", "plaid"),
                        pal="pastel", ctx="sleep"),
    "nightgown": G("Nightgown", "outer_top", "f", ["cozy", "traditional", "modest"], cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"),
                   warmth=0.35, formality=0.0, shape={"kind": "dress", "sleeve": "long", "length": "ankle", "skirt": "full"}, pal="white",
                   ctx="sleep"),
    "dressing_gown": G("Dressing Gown", "jacket", "u", ["cozy", "comfortable"], cover=T_LONG + ("thighs", "shins"), warmth=0.6, formality=0.1,
                       shape={"kind": "coat", "length": "shin", "belt": True}, pal="rich", ctx="sleep"),
}

# occupations to profession names used by stations/jobs
OCC_ALIAS = {"barkeep": ["barkeep"], "cook": ["cook", "baker"], "laborer": ["miner", "builder", "mason", "lumberjack"]}

STYLE_TAGS = ["casual", "modern", "sporty", "preppy", "trendy", "rustic", "practical", "outdoorsy", "traditional", "elegant",
              "aristocratic", "formal", "professional", "neat", "flashy", "flirtatious", "romantic", "modest", "quaint", "cozy",
              "rebellious", "punk", "menacing", "rough", "destitute", "spiritual", "bohemian", "natural", "intellectual", "bookish",
              "cool", "secretive", "cheerful", "rugged", "disciplined", "lawful", "martial", "humble", "regal"]


def garment(template, rng, q=1, color=None, gender=None):
    t = CLOTHES[template]
    pal = PALETTES[t["pal"]]
    col = color or rng.choice(pal)
    col2 = rng.choice(PALETTES["dark"] + PALETTES["white"]) if rng.random() < 0.6 else rng.choice(pal)
    pat = rng.choice(t["pat"])
    return {"k": "cloth:" + template, "n": 1, "q": int(clamp(q, 1, 5)), "slot": t["slot"], "col": col, "col2": col2, "pat": pat,
            "name": t["name"], "seed": rng.randint(0, 2 ** 30)}


def template_of(inst):
    return CLOTHES.get(inst["k"].split(":", 1)[1]) if inst and inst.get("k", "").startswith("cloth:") else None


def degrade_on_trade(inst):
    """Trading/selling a garment always drops it one quality level (to the floor of 5)."""
    if inst and inst.get("k", "").startswith("cloth:"):
        inst["q"] = min(5, int(inst.get("q", 1)) + 1)
    return inst


def value_of(inst):
    t = template_of(inst)
    if not t:
        return 1.0
    lo, hi = t["wealth"]
    base = 3.0 + 6.0 * (lo + hi) / 2.0 + t["formal"] * 12.0
    if t["slot"] in ("jacket",):
        base *= 1.6
    return round(base * {1: 1.0, 2: 0.75, 3: 0.5, 4: 0.3, 5: 0.12}[int(inst.get("q", 1))], 2)


def coverage(outfit):
    """Set of covered body regions from an outfit dict slot -> instance."""
    cov = set()
    for slot, inst in outfit.items():
        t = template_of(inst)
        if t:
            cov.update(t["cover"])
    return cov


def outfit_warmth(outfit):
    w = 0.0
    for slot, inst in outfit.items():
        t = template_of(inst)
        if t:
            w += t["warmth"] * (1.0 - 0.1 * (int(inst.get("q", 1)) - 1))
    return w


def outfit_formality(outfit):
    vals = [template_of(i)["formal"] for i in outfit.values() if template_of(i)]
    return sum(vals) / len(vals) if vals else 0.0


# underwear is not being dressed: the private parts covered by nothing but underwear count as mostly bare (briefs
# alone, or a bra or a chest wrap with nothing over it - a plain undershirt over trousers is ordinary dress)
UNDERWEAR_BARE = {"pelvis": 0.6, "buttocks": 0.6, "chest": 0.5}


def modesty_state(outfit):
    """0 = fully dressed .. 1 = nothing on.  Weighted by what a public setting expects to be covered; standing about in
    nothing but underwear counts for a good deal more than an inch of bare skin."""
    weights = {"chest": 0.22, "pelvis": 0.3, "buttocks": 0.18, "abdomen": 0.06, "thighs": 0.08, "back": 0.04, "feet": 0.04,
               "upper_arms": 0.02, "shins": 0.03, "neck": 0.01, "forearms": 0.02}
    outer, inner = set(), set()
    for slot, inst in (outfit or {}).items():
        t = template_of(inst)
        if not t:
            continue
        if t["slot"] in ("inner_top", "inner_bottom"):
            if t["slot"] == "inner_top" and len(t["cover"]) > 1:
                outer.update(t["cover"])          # an undershirt, a camisole or a chemise is something to be seen in
            else:
                inner.update(t["cover"])
        else:
            outer.update(t["cover"])
    exposed = 0.0
    for r, w in weights.items():
        if r in outer:
            continue
        exposed += w * (UNDERWEAR_BARE.get(r, 0.0) if r in inner else 1.0)
    return round(clamp(exposed / sum(weights.values())), 3)


def _score(t, sex, tags, occ, culture, wealth_tier, season, work):
    if t["g"] != "u" and t["g"] != sex:
        return -1e9
    lo, hi = t["wealth"]
    if wealth_tier < lo - 0.5 or wealth_tier > hi + 1.5:
        return -1e9
    s = 0.0
    if t["cult"] is not None:
        s += 1.2 if culture in t["cult"] else -3.0
    for tg in t["tags"]:
        s += tags.get(tg, 0.0) * 1.4
    if work and occ:
        if occ in t["occ"]:
            s += 6.0
        elif t["occ"]:
            s -= 2.5
    elif t["occ"] and not work:
        s -= 1.0 if "formal" not in t["tags"] else 0.0
    warm_need = {"winter": 0.8, "autumn": 0.45, "spring": 0.35, "summer": 0.1}.get(season, 0.3)
    s -= abs(t["warmth"] - warm_need) * 1.2
    if wealth_tier <= 0.5 and "destitute" in t["tags"]:
        s += 2.0
    if wealth_tier >= 3 and t["formal"] > 0.7:
        s += 1.0
    return s


# garments that are for adults only; children's clothes are modest and plain
ADULT_ONLY = {"crop_top", "crop_hoodie", "off_shoulder_top", "mini_skirt", "pleated_mini", "denim_shorts", "cocktail_dress", "gown",
              "heels", "stockings", "thigh_highs", "lace_bra", "lace_panties", "scrap_harness", "bodice", "loincloth", "binding_wrap",
              "swim_bottoms", "silk_blouse", "pantsuit_blazer", "wide_trousers", "wrap_dress", "evening_suit", "leather_trousers",
              "breastplate", "smith_apron", "cassock", "fedora", "ankle_boots"}
CHILD_INNER_TOPS = {"undershirt", "tank_undershirt", "camisole", "chemise", "thermal_top"}


def age_ok(key, age):
    if age >= 18:
        return True
    t = CLOTHES[key]
    if key in ADULT_ONLY or "flirtatious" in t["tags"]:
        return False
    if t["slot"] == "inner_top" and age < 13 and key not in CHILD_INNER_TOPS:
        return False
    return True


def pick(slot, rng, sex, tags, occ, culture, wealth_tier, season="spring", work=False, exclude=(), ctx=None, age=30):
    best = []
    for key, t in CLOTHES.items():
        if t["slot"] != slot or key in exclude or not age_ok(key, age):
            continue
        if t.get("ctx") and t["ctx"] != ctx:
            continue
        sc = _score(t, sex, tags, occ, culture, wealth_tier, season, work)
        if sc > -1e8:
            best.append((sc + rng.random() * 1.5, key))
    if not best:
        return None
    best.sort(reverse=True)
    return best[0][1]


def make_outfit(rng, sex, tags, occ, culture, wealth_tier, season="spring", work=False, quality_bias=0.0, age=30):
    """Generate a full outfit (slot -> garment instance) for a person.

    tags: persona tag weights (dict tag -> 0..1); occ: profession or None; wealth_tier 0..4.
    Poor people get worn garments (higher q numbers), the rich get new ones.
    """
    outfit = {}
    def q_for():
        base = 1.0 + (4.0 - wealth_tier) * 0.7 + quality_bias + rng.uniform(-0.8, 1.0)
        return int(round(clamp(base, 1, 5)))
    top = pick("outer_top", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age)
    one_piece = top and CLOTHES[top]["shape"].get("kind") in ("dress", "robe")
    for slot in BASE_SLOTS:
        if slot == "outer_top":
            key = top
        elif slot == "outer_bottom" and one_piece:
            continue
        elif slot == "inner_top" and sex == "m" and rng.random() < 0.35 and not tags.get("formal"):
            continue  # many men skip an undershirt
        else:
            key = pick(slot, rng, sex, tags, occ, culture, wealth_tier, season, work, age=age)
        if key:
            outfit[slot] = garment(key, rng, q_for())
    # overalls cover the top: wear a shirt under them, not over
    # face: glasses by persona (intellectual/near-sighted) or work goggles
    if tags.get("intellectual", 0) + tags.get("bookish", 0) > 0.6 or tags.get("_myopia", 0) > 0.5 or rng.random() < 0.1:
        key = pick("face", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age)
        if key:
            outfit["face"] = garment(key, rng, q_for())
    # optional 8th slot hat, and jacket layer
    hat_drive = tags.get("outdoorsy", 0) + tags.get("aristocratic", 0) + tags.get("rustic", 0) * 0.8 + (0.6 if season == "winter" else 0)
    if work and occ in ("farmer", "guard", "soldier", "builder", "miner", "cook", "baker", "beekeeper", "shepherd"):
        hat_drive += 0.9
    if rng.random() < hat_drive * 0.5:
        key = pick("hat", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age)
        if key:
            outfit["hat"] = garment(key, rng, q_for())
    jacket_drive = (0.9 if season == "winter" else 0.4 if season == "autumn" else 0.1) + tags.get("formal", 0) + tags.get("professional", 0) * 0.6
    if work and occ in ("blacksmith", "baker", "butcher", "tanner", "cook", "potter", "glassblower", "brewer", "barkeep", "doctor",
                        "alchemist", "guard", "executive", "banker", "cheesemaker"):
        jacket_drive += 1.2
    if rng.random() < jacket_drive * 0.6:
        key = pick("jacket", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age)
        if key:
            outfit["jacket"] = garment(key, rng, q_for())
    return outfit


def wardrobe_for(rng, sex, tags, occ, culture, wealth_tier, age=30):
    """Work outfit, casual outfit, cold-weather layer and sleepwear stock for a home wardrobe (age-appropriate)."""
    work = make_outfit(rng, sex, tags, occ, culture, wealth_tier, "spring", work=True, age=age)
    casual = make_outfit(rng, sex, tags, None, culture, wealth_tier, "spring", work=False, age=age)
    winter = make_outfit(rng, sex, tags, None, culture, wealth_tier, "winter", work=False, age=age)
    extra = []
    for slot in ("jacket", "hat"):
        if slot in winter:
            extra.append(winter[slot])
    # nightwear: pyjamas or a nightgown (and maybe a dressing gown) to change into for bed
    return {"work": work, "casual": casual, "extra": extra, "sleep": nightwear_set(rng, sex, age, wealth_tier)}


def nightwear_set(rng, sex, age=30, wealth_tier=2):
    """Pyjamas or a nightgown (and sometimes a dressing gown) to change into for bed."""
    sleep = {}

    def nightwear(slot):
        keys = [k for k, t in CLOTHES.items() if t.get("ctx") == "sleep" and t["slot"] == slot and t["g"] in ("u", sex) and age_ok(k, age)]
        return rng.choice(keys) if keys else None
    top = nightwear("outer_top")
    if top:
        sleep["outer_top"] = garment(top, rng, 2)
        if CLOTHES[top]["shape"].get("kind") not in ("dress", "robe"):
            bot = nightwear("outer_bottom")
            if bot:
                sleep["outer_bottom"] = garment(bot, rng, 2)
    if rng.random() < 0.35 and wealth_tier >= 2:
        dg = nightwear("jacket")
        if dg:
            sleep["jacket"] = garment(dg, rng, 2)
    return sleep


def client_templates():
    """Shape data the browser needs to paint garments."""
    return {k: {"slot": t["slot"], "shape": t["shape"], "name": t["name"], "icon": t["icon"], "g": t["g"]} for k, t in CLOTHES.items()}
