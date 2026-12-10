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

Peoples with a dress code of their own (CULTURE_DRESS: the generation-2
Neon Prefectures and Elder Remnant) wear only their own clothes and a few
shared ones; kits hold an outfit together (zori and a haori with a kimono),
and uniforms stay with their trade at work.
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
    # generation 2: the Neon Prefectures
    "yukata": ["#1e2e6a", "#f2f0ea", "#9cc4e4", "#f0a8c0", "#b8a0d8", "#c83a3a", "#1a2440", "#9adac0"],
    "kimono": ["#a01830", "#5a1a4a", "#1a2a5a", "#1a5a3a", "#c8a040", "#efe4cc", "#18141a"],
    "indigo": ["#2a3a6a", "#1e2a44", "#5a5e66", "#3e5a44", "#5a4430", "#24345e"],
    "street": ["#1c1c1e", "#7a7a7e", "#e8e2d0", "#9aae94", "#b8a8d8", "#d0a840", "#1e2a4a", "#f2f2f2"],
    "mask": ["#f4f4f2", "#d8d8dc", "#1e1e22", "#f2c8d0", "#c8dcf0"],
    "konbini": ["#2a6ac0", "#2a9a6a", "#e0782a", "#5aa0d8"],
    "neon": ["#9a3ae0", "#e03aa0", "#2ad0e0", "#9ae03a", "#f0e040"],
    "cafe": ["#efe8da", "#f6f4ee", "#2a2a2a", "#8a9a7a", "#4a5e80"],
    "tobi": ["#b8a878", "#3a3a3e", "#1e2a4a", "#5a6a3a", "#5a3a6a"],
    "cargo": ["#a89a6e", "#5a6440", "#2a2a2c", "#8a8a84", "#c8b88a"],
    "hakama": ["#1e2448", "#3a3a40", "#5a1e2a", "#3a2450", "#5c5c64"],
    "school": ["#1e2648", "#2e2e34", "#1e3a2a", "#5a1e28", "#c8b890"],
    "geta": ["#c8a070", "#a87850", "#d8b888"],
    "zori": ["#efe4cc", "#c8a040", "#b02a2a", "#1a1a1a"],
    "haori": ["#18181c", "#2e2e34", "#1e2a4a", "#1e3a2e", "#4a1e3a"],
    "happi": ["#1e3a8a", "#c03030", "#e0e0e0", "#1a1a1a"],
    "bomber": ["#4a5a3a", "#1c1c1e", "#1e2a4a", "#6a1e2a", "#e8b8c8"],
    "kanzashi": ["#f2a8c0", "#e04a6a", "#f6f0e8", "#d8b048", "#b8a0e0"],
    "suit": ["#1c1c22", "#2a2e3a", "#3a3e48", "#1e2440"],
    "police": ["#1e2a4a", "#1a2238", "#2a3450"],
    # generation 2: the Elder Remnant - deep blues and teals with gold, jade and undyed linen
    "elder": ["#1e3a6e", "#14506a", "#1d5f73", "#243c78", "#16465a", "#2a4f7a"],
    "elder_rich": ["#101e4a", "#0e3c50", "#1a2a6a", "#0c4a4a", "#f2efe6", "#26215a"],
    "elder_plain": ["#6a6a62", "#5a5048", "#4e5a58", "#7a7266", "#556460"],
    "elder_pale": ["#e8ece8", "#cfe3e0", "#d8e4ee", "#bcd6d2"],
    "elder_work": ["#4a5a66", "#8a4a2a", "#a8803a", "#5a6a3a", "#3e4e5a"],
    "elder_moss": ["#4a5a3a", "#3e4a3a", "#56604a", "#5a5040"],
    "elder_leather": ["#5a3e28", "#6e4a2e", "#4a3424", "#7a5a3a"],
    "elder_sash": ["#d8b048", "#1d6f73", "#8a2a3a", "#2a4f9a"],
    "keeper": ["#f2efe6", "#e6e2d4", "#1a2a5a", "#203a6a"],
    "jade": ["#3a8a6a", "#2e7a5e", "#4a9a78", "#2a6a58"],
    "gold": ["#d8b048", "#c8a040", "#e0c060"],
    "linen": ["#ece6d8", "#e2dccb", "#d8d4c8", "#f0ece2"],
}


def G(name, slot, gender, tags, occ=(), cultures=None, wealth=(0, 4), warmth=0.2, formality=0.3, cover=(), pal="muted",
      shape=None, pattern=("solid",), icon=None, ctx=None, kit=None, needs=None, sole=False, uniform=False, season=None):
    """kit: a matching set the garment belongs to (worn with others of its kit, clashing with another kit's);
    needs: a kit the outfit must already include for this garment to be put on at all (tabi socks need wafuku);
    sole: once it is on, socks, shoes, hat and jacket come from its own kit alone (zori with a kimono, not sneakers);
    uniform: worn only by the trades in occ, and only at work (shrine vestments, a warden's scale coat);
    season: the season it is worn in above all (a yukata in summer), preferred then."""
    t = {"name": name, "slot": slot, "g": gender, "tags": list(tags), "occ": list(occ), "cult": cultures, "wealth": wealth, "ctx": ctx,
         "warmth": warmth, "formal": formality, "cover": list(cover), "pal": pal, "shape": shape or {}, "pat": list(pattern),
         "icon": icon or {"inner_top": "undershirt", "outer_top": "shirt", "inner_bottom": "underwear",
                          "outer_bottom": "pants", "feet_inner": "socks", "feet_outer": "shoes", "face": "glasses",
                          "hat": "hat", "jacket": "jacket"}[slot]}
    if kit:
        t["kit"] = kit
    if needs:
        t["needs"] = needs
    if sole:
        t["sole"] = True
    if uniform:
        t["uniform"] = True
    if season:
        t["season"] = season
    return t


TOP = ("chest", "abdomen", "back")
T_SHORT = TOP + ("upper_arms",)
T_LONG = TOP + ("upper_arms", "forearms")
LEGS = ("pelvis", "buttocks", "thighs", "shins")
ROBE = T_LONG + LEGS                 # a long-sleeved garment to the ankle: robes, kimono, yukata
CLOTHES = {
    # --- face -----------------------------------------------------------
    "round_glasses": G("Round Glasses", "face", "u", ["intellectual", "bookish", "quaint"], ("scribe", "librarian", "teacher", "doctor"),
                       shape={"kind": "glasses", "frame": "round"}, pal="dark"),
    "square_glasses": G("Square Glasses", "face", "u", ["modern", "professional", "intellectual"], ("clerk", "executive", "banker"),
                        cultures=("meridian", "iron", "neo"), shape={"kind": "glasses", "frame": "square"}, pal="dark"),
    "spectacles": G("Wire Spectacles", "face", "u", ["elderly", "intellectual"], ("jeweler", "tinkerer", "printer"),
                    shape={"kind": "glasses", "frame": "wire"}, pal="rich"),
    "sunglasses": G("Sunglasses", "face", "u", ["cool", "flashy", "sporty"], cultures=("meridian", "sun", "neo"), wealth=(1, 4),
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
    "tshirt": G("T-Shirt", "outer_top", "u", ["casual", "modern", "sporty"], cultures=("meridian", "iron", "sun", "ashen", "neo"),
                cover=T_SHORT, shape={"kind": "tee", "sleeve": "short", "neck": "crew", "length": "hip"},
                pattern=("solid", "stripes", "print"), pal="bright"),
    "graphic_tee": G("Band Tee", "outer_top", "u", ["rebellious", "punk", "musical", "casual"], cultures=("meridian", "ashen", "iron", "neo"),
                     cover=T_SHORT, shape={"kind": "tee", "sleeve": "short", "neck": "crew", "length": "hip"}, pattern=("print",),
                     pal="dark"),
    "crop_top": G("Crop Top", "outer_top", "f", ["flashy", "sporty", "flirtatious", "trendy"], cultures=("meridian", "sun"),
                  cover=("chest", "back"), shape={"kind": "tee", "sleeve": "short", "neck": "scoop", "length": "crop"}, pal="bright"),
    "tank_top": G("Tank Top", "outer_top", "u", ["sporty", "casual", "rough"], cultures=("meridian", "sun", "ashen", "iron"),
                  cover=TOP, shape={"kind": "tank", "neck": "scoop", "length": "hip"}, pal="bright"),
    "polo": G("Polo Shirt", "outer_top", "u", ["preppy", "sporty", "neat"], cultures=("meridian", "aurelian", "neo"), wealth=(2, 4),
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
    "sweater": G("Wool Sweater", "outer_top", "u", ["cozy", "casual", "quaint"], cultures=("frost", "hearth", "stone", "meridian", "iron", "neo"),
                 cover=T_LONG + ("neck",), warmth=0.7, shape={"kind": "sweater", "sleeve": "long", "neck": "turtle"},
                 pattern=("solid", "knit"), pal="earthy"),
    "hoodie": G("Hoodie", "outer_top", "u", ["casual", "modern", "secretive", "sporty"], cultures=("meridian", "iron", "ashen", "neo"),
                cover=T_LONG, warmth=0.55, shape={"kind": "sweater", "sleeve": "long", "neck": "hood", "pocket": True}, pal="muted"),
    "robe": G("Robe", "outer_top", "u", ["spiritual", "humble", "traditional"], ("priest", "scribe", "alchemist"),
              cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, formality=0.5,
              shape={"kind": "robe", "sleeve": "long", "length": "ankle", "hood": True}, pal="earthy"),
    "desert_robe": G("Desert Robe", "outer_top", "u", ["desert", "traditional"], cultures=("sun",),
                     cover=T_LONG + ("pelvis", "buttocks", "thighs", "shins"), warmth=0.1,
                     shape={"kind": "robe", "sleeve": "long", "length": "ankle"}, pal="white"),
    "sundress": G("Sundress", "outer_top", "f", ["romantic", "casual", "quaint", "cheerful"],
                  cultures=("hearth", "meridian", "sun", "verdant", "aurelian", "neo"),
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
    "cocktail_dress": G("Cocktail Dress", "outer_top", "f", ["flashy", "flirtatious", "elegant", "trendy"],
                        cultures=("meridian", "aurelian", "sun", "neo"), wealth=(2, 4), cover=TOP + ("pelvis", "buttocks", "thighs"), formality=0.85,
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
    "athletic_top": G("Athletic Top", "outer_top", "f", ["sporty", "active", "preppy", "trendy"], cultures=("meridian", "neo"), wealth=(1, 4),
                      cover=TOP + ("upper_arms",), shape={"kind": "tee", "sleeve": "short", "neck": "scoop", "fit": "tight",
                                                         "length": "waist"}, pal="pastel"),
    "crop_hoodie": G("Cropped Hoodie", "outer_top", "f", ["rebellious", "trendy", "casual"], cultures=("meridian", "iron", "ashen"),
                     cover=("chest", "back", "upper_arms", "forearms"), warmth=0.4,
                     shape={"kind": "sweater", "sleeve": "long", "neck": "hood", "length": "crop"}, pal="dark"),
    "frilly_blouse": G("Frilly Blouse", "outer_top", "f", ["romantic", "modest", "kind", "gentle", "quaint"],
                       cultures=("hearth", "aurelian", "meridian", "verdant", "neo"), cover=T_SHORT,
                       shape={"kind": "shirt", "sleeve": "puff", "neck": "ruffle", "length": "waist", "bow": True}, pal="white"),
    "oversized_sweater": G("Oversized Sweater", "outer_top", "f", ["comfortable", "shy", "gentle", "cozy"],
                           cultures=("meridian", "frost", "hearth", "iron", "neo"), cover=T_LONG + ("pelvis",), warmth=0.75,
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
    "jeans": G("Jeans", "outer_bottom", "u", ["casual", "modern", "rugged"], cultures=("meridian", "iron", "ashen", "sun", "neo"),
               cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, shape={"kind": "pants", "length": "full", "fit": "regular",
                                                                                   "seams": True}, pal="denim"),
    "skinny_jeans": G("Skinny Jeans", "outer_bottom", "u", ["trendy", "modern", "flashy"], cultures=("meridian", "neo"),
                      cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4, shape={"kind": "pants", "length": "full", "fit": "tight"},
                      pal="denim"),
    "yoga_pants": G("Yoga Pants", "outer_bottom", "f", ["preppy", "sporty", "trendy", "active"], cultures=("meridian", "sun"), wealth=(1, 4),
                    cover=("pelvis", "buttocks", "thighs", "shins"), shape={"kind": "pants", "length": "full", "fit": "skin",
                                                                            "flare": True}, pal="dark"),
    "leggings": G("Leggings", "outer_bottom", "f", ["sporty", "casual", "trendy"], cultures=("meridian", "iron", "neo"),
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
    "long_skirt": G("Long Skirt", "outer_bottom", "f", ["modest", "traditional", "quaint"],
                    cultures=("hearth", "aurelian", "frost", "stone", "verdant", "sun", "neo"), cover=("pelvis", "buttocks", "thighs", "shins"),
                    warmth=0.3, shape={"kind": "skirt", "length": "ankle", "fit": "full"}, pal="earthy"),
    "mini_skirt": G("Mini Skirt", "outer_bottom", "f", ["flashy", "flirtatious", "trendy", "rebellious"], cultures=("meridian", "ashen"),
                    cover=("pelvis", "buttocks"), shape={"kind": "skirt", "length": "mini", "fit": "tight"}, pattern=("solid", "plaid"),
                    pal="bright"),
    "pleated_skirt": G("Pleated Skirt", "outer_bottom", "f", ["preppy", "neat", "quaint"], cultures=("meridian", "aurelian", "hearth", "neo"),
                       cover=("pelvis", "buttocks", "thighs"), shape={"kind": "skirt", "length": "knee", "fit": "pleated"},
                       pattern=("solid", "plaid"), pal="muted"),
    "shorts": G("Shorts", "outer_bottom", "u", ["casual", "sporty", "beach"], cultures=("meridian", "sun", "verdant", "neo"),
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
    "pleated_mini": G("Pleated Mini Skirt", "outer_bottom", "f", ["rebellious", "outgoing", "trendy"],
                      cultures=("meridian", "aurelian", "iron", "neo"), cover=("pelvis", "buttocks", "thighs"),
                      shape={"kind": "skirt", "length": "mini", "fit": "pleated"}, pattern=("solid", "plaid"), pal="dark"),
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
    "sneakers": G("Sneakers", "feet_outer", "u", ["sporty", "casual", "modern"], cultures=("meridian", "iron", "ashen", "neo"), cover=("feet",),
                  shape={"kind": "shoes", "style": "sneaker"}, pal="bright"),
    "loafers": G("Loafers", "feet_outer", "u", ["neat", "preppy", "professional"], ("clerk", "banker", "teacher", "merchant"),
                 wealth=(1, 4), cover=("feet",), formality=0.7, shape={"kind": "shoes", "style": "loafer"}, pal="earthy"),
    "oxfords": G("Oxford Shoes", "feet_outer", "m", ["formal", "aristocratic", "professional"], ("executive", "banker", "noble"),
                 wealth=(2, 4), cover=("feet",), formality=0.95, shape={"kind": "shoes", "style": "oxford", "shine": True}, pal="dark"),
    "heels": G("Heels", "feet_outer", "f", ["elegant", "flashy", "flirtatious"], ("executive", "noble"), wealth=(2, 4), cover=("feet",),
               formality=0.9, shape={"kind": "shoes", "style": "heel"}, pal="rich"),
    "flats": G("Flats", "feet_outer", "f", ["neat", "casual", "quaint"], cover=("feet",), shape={"kind": "shoes", "style": "flat"}, pal="pastel"),
    "sandals": G("Sandals", "feet_outer", "u", ["casual", "beach", "spiritual", "bohemian"],
                 cultures=("sun", "verdant", "meridian", "aurelian", "neo"), cover=("feet",), shape={"kind": "sandals"}, pal="earthy"),
    "clogs": G("Wooden Clogs", "feet_outer", "u", ["rustic", "traditional", "quaint"], ("farmer", "baker", "cheesemaker"),
               cultures=("hearth",), cover=("feet",), shape={"kind": "shoes", "style": "clog"}, pal="earthy"),
    "fur_boots": G("Fur Boots", "feet_outer", "u", ["outdoorsy", "rugged"], cultures=("frost", "stone"), cover=("feet", "shins"), warmth=0.9,
                   shape={"kind": "boots", "height": "calf", "fur": True}, pal="earthy"),
    "combat_boots": G("Combat Boots", "feet_outer", "u", ["menacing", "rebellious", "disciplined", "punk"], ("guard", "soldier", "thug"),
                      cultures=("ashen", "iron", "meridian"), cover=("feet", "shins"), shape={"kind": "boots", "height": "mid", "laces": True},
                      pal="dark"),
    "worn_shoes": G("Worn Shoes", "feet_outer", "u", ["destitute", "plain"], wealth=(0, 1), cover=("feet",),
                    shape={"kind": "shoes", "style": "plain", "holes": True}, pal="earthy"),
    "high_tops": G("High-Top Sneakers", "feet_outer", "u", ["rebellious", "casual", "sporty", "impulsive"],
                   cultures=("meridian", "iron", "ashen", "neo"), cover=("feet",), shape={"kind": "shoes", "style": "sneaker", "high": True},
                   pal="dark"),
    # --- hats (optional 8th slot) ---------------------------------------------------
    "straw_hat": G("Straw Hat", "hat", "u", ["rustic", "outdoorsy", "cheerful"], ("farmer", "shepherd", "beekeeper", "florist"),
                   shape={"kind": "hat", "style": "straw", "brim": 3}, pal="earthy", icon="hat"),
    "flat_cap": G("Flat Cap", "hat", "m", ["working", "quaint", "rough"], ("miner", "laborer", "printer", "tinkerer"),
                  cultures=("iron", "hearth"), shape={"kind": "hat", "style": "cap"}, pal="muted"),
    "top_hat": G("Top Hat", "hat", "m", ["aristocratic", "flashy", "formal"], ("noble", "banker", "executive"), wealth=(3, 4),
                 cultures=("aurelian", "iron", "hearth"), formality=1.0, shape={"kind": "hat", "style": "top"}, pal="dark"),
    "sun_hat": G("Sun Hat", "hat", "f", ["elegant", "romantic", "beach"], wealth=(1, 4), shape={"kind": "hat", "style": "wide"}, pal="pastel"),
    "beanie": G("Beanie", "hat", "u", ["casual", "cozy", "rebellious"], cultures=("meridian", "iron", "frost", "ashen", "neo"), warmth=0.5,
                shape={"kind": "hat", "style": "beanie"}, pal="bright"),
    "baseball_cap": G("Baseball Cap", "hat", "u", ["sporty", "casual", "modern"], cultures=("meridian", "neo"),
                      shape={"kind": "hat", "style": "baseball"}, pal="bright"),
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
    "hard_hat": G("Hard Hat", "hat", "u", ["practical", "working"], ("builder", "miner"), cultures=("meridian", "iron", "neo"),
                  shape={"kind": "hat", "style": "hardhat"}, pal="bright"),
    "boater": G("Boater Hat", "hat", "u", ["refined", "romantic", "traditional", "elegant"], cultures=("aurelian", "hearth", "meridian"),
                wealth=(1, 4), shape={"kind": "hat", "style": "boater"}, pal="straw"),
    "frog_hood": G("Frog Hood", "hat", "u", ["funny", "outgoing", "playful"], cultures=("meridian", "verdant", "hearth", "neo"), warmth=0.5,
                   shape={"kind": "hat", "style": "animal_hood", "animal": "frog"}, pal="frog"),
    "fox_hood": G("Fox Hood", "hat", "u", ["funny", "outgoing", "playful"], cultures=("meridian", "frost", "hearth", "neo"), warmth=0.5,
                  shape={"kind": "hat", "style": "animal_hood", "animal": "fox"}, pal="fox"),
    "bunny_hood": G("Bunny Hood", "hat", "f", ["gentle", "shy", "playful"], cultures=("meridian", "aurelian", "hearth", "neo"), warmth=0.5,
                    shape={"kind": "hat", "style": "animal_hood", "animal": "bunny"}, pal="bunny"),
    "bear_hood": G("Bear Hood", "hat", "u", ["comfortable", "funny", "playful"], cultures=("meridian", "frost", "stone", "neo"), warmth=0.6,
                   shape={"kind": "hat", "style": "animal_hood", "animal": "bear"}, pal="bear"),
    # --- jackets (optional layer over the outer top) ----------------------------------
    "suit_jacket": G("Suit Jacket", "jacket", "m", ["formal", "professional", "aristocratic"], ("executive", "banker", "noble"), wealth=(2, 4),
                     cover=T_LONG, warmth=0.4, formality=1.0, shape={"kind": "jacket", "style": "suit", "lapels": True}, pal="dark"),
    "blazer": G("Blazer", "jacket", "f", ["professional", "elegant", "preppy"], ("executive", "banker", "clerk", "teacher"), wealth=(2, 4),
                cover=T_LONG, warmth=0.35, formality=0.85, shape={"kind": "jacket", "style": "blazer", "lapels": True}, pal="rich"),
    "lab_coat": G("Lab Coat", "jacket", "u", ["professional", "intellectual", "clean"], ("doctor", "alchemist", "scholar"),
                  cover=T_LONG + ("thighs",), formality=0.6, shape={"kind": "coat", "length": "knee"}, pal="white"),
    "leather_jacket": G("Leather Jacket", "jacket", "u", ["rebellious", "cool", "punk", "menacing"], cultures=("meridian", "ashen", "iron", "neo"),
                        cover=T_LONG, warmth=0.5, shape={"kind": "jacket", "style": "biker", "zip": True}, pal="dark"),
    "apron": G("Work Apron", "jacket", "u", ["practical", "working"], ("blacksmith", "baker", "butcher", "tanner", "cook", "potter",
                                                                     "glassblower", "brewer", "barkeep", "cheesemaker", "barista",
                                                                     "noodle_chef"),
               cover=("chest", "abdomen", "thighs"), shape={"kind": "apron"}, pal="earthy"),
    "wool_coat": G("Wool Coat", "jacket", "u", ["cozy", "neat", "outdoorsy"],
                   cultures=("frost", "hearth", "iron", "stone", "aurelian", "meridian", "neo"), cover=T_LONG + ("thighs",), warmth=0.85,
                   shape={"kind": "coat", "length": "knee", "buttons": True}, pal="earthy"),
    "fur_cloak": G("Fur Cloak", "jacket", "u", ["rugged", "regal", "outdoorsy"], cultures=("frost", "stone"), wealth=(1, 4),
                   cover=("back", "upper_arms", "neck"), warmth=1.0, shape={"kind": "cloak", "fur": True}, pal="earthy"),
    "trench_coat": G("Trench Coat", "jacket", "u", ["secretive", "professional", "cool"], cultures=("meridian", "iron", "neo"), wealth=(1, 4),
                     cover=T_LONG + ("thighs", "shins"), warmth=0.6, shape={"kind": "coat", "length": "shin", "belt": True}, pal="earthy"),
    "denim_jacket": G("Denim Jacket", "jacket", "u", ["casual", "rebellious", "rustic"], cultures=("meridian", "iron", "neo"), cover=T_LONG,
                      warmth=0.4, shape={"kind": "jacket", "style": "denim"}, pal="denim"),
    "guard_tabard": G("Guard Tabard", "jacket", "u", ["lawful", "disciplined", "martial"], ("guard", "soldier"),
                      cover=("chest", "abdomen", "back"), shape={"kind": "tabard", "insignia": True}, pal="rich"),
    "cardigan": G("Cardigan", "jacket", "f", ["cozy", "quaint", "bookish", "modest"], ("librarian", "teacher", "scribe"), cover=T_LONG,
                  warmth=0.45, shape={"kind": "jacket", "style": "cardigan", "buttons": True}, pal="pastel"),
    "raincoat": G("Raincoat", "jacket", "u", ["practical", "outdoorsy"], cultures=("meridian", "hearth", "iron", "frost", "neo"),
                  cover=T_LONG + ("thighs",), warmth=0.3, shape={"kind": "coat", "length": "thigh", "hood": True}, pal="bright"),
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
                     cultures=("meridian", "iron", "neo"), cover=("chest", "abdomen", "back"), shape={"kind": "tabard"}, pal="bright"),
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
                         cultures=("meridian", "iron", "aurelian", "neo"), wealth=(2, 4), cover=T_LONG, warmth=0.4, formality=0.95,
                         shape={"kind": "jacket", "style": "blazer", "lapels": True}, pal="dark"),
    "wide_trousers": G("Wide-Leg Trousers", "outer_bottom", "f", ["elegant", "professional", "modern"], ("executive", "banker", "merchant"),
                       cultures=("meridian", "iron", "aurelian", "neo"), wealth=(2, 4), cover=("pelvis", "buttocks", "thighs", "shins"),
                       formality=0.85, shape={"kind": "pants", "fit": "wide", "length": "ankle"}, pal="dark"),
    "turtleneck": G("Turtleneck", "outer_top", "u", ["elegant", "intellectual", "modern", "cool"], cultures=("meridian", "iron", "frost", "neo"),
                    wealth=(1, 4), cover=T_LONG + ("neck",), warmth=0.6, formality=0.65,
                    shape={"kind": "sweater", "sleeve": "long", "neck": "turtle"}, pal="dark"),
    "wrap_dress": G("Wrap Dress", "outer_top", "f", ["elegant", "romantic", "modern", "trendy"],
                    cultures=("meridian", "aurelian", "sun", "verdant", "neo"), wealth=(1, 4), cover=T_SHORT + ("pelvis", "buttocks", "thighs"),
                    formality=0.7,
                    shape={"kind": "dress", "sleeve": "short", "length": "knee", "skirt": "flared", "neck": "v"},
                    pattern=("solid", "floral", "dots"), pal="rich"),
    "evening_suit": G("Evening Suit Jacket", "jacket", "m", ["formal", "elegant", "aristocratic", "flashy"], ("noble", "executive", "musician"),
                      wealth=(3, 4), cover=T_LONG, warmth=0.4, formality=1.0, shape={"kind": "jacket", "style": "suit", "lapels": True},
                      pal="dark"),
    "pea_coat": G("Pea Coat", "jacket", "u", ["neat", "cool", "outdoorsy", "modern"], cultures=("meridian", "iron", "frost", "hearth", "neo"),
                  wealth=(1, 4), cover=T_LONG + ("thighs",), warmth=0.8, shape={"kind": "coat", "length": "thigh", "buttons": True}, pal="dark"),
    "leather_trousers": G("Leather Trousers", "outer_bottom", "u", ["rebellious", "cool", "punk"], cultures=("meridian", "ashen", "iron"),
                          wealth=(1, 4), cover=("pelvis", "buttocks", "thighs", "shins"), warmth=0.4,
                          shape={"kind": "pants", "fit": "slim", "length": "ankle", "mat": "leather"}, pal="dark"),
    "ankle_boots": G("Ankle Boots", "feet_outer", "u", ["trendy", "elegant", "cool", "modern"], cultures=("meridian", "iron", "aurelian", "neo"),
                     wealth=(1, 4), cover=("feet",), shape={"kind": "boots", "height": "ankle"}, pal="dark"),
    "fedora": G("Fedora", "hat", "u", ["cool", "secretive", "elegant"], cultures=("meridian", "iron"), wealth=(1, 4), formality=0.7,
                shape={"kind": "hat", "style": "boater"}, pal="dark"),
    "beret": G("Beret", "hat", "u", ["creative", "bohemian", "intellectual", "romantic"], cultures=("meridian", "aurelian", "hearth", "neo"),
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
    # --- generation 2: the Neon Prefectures ------------------------------------------------------------
    # Street fashion of the glass-tower towns worn side by side with the wafuku (kimono, yukata, hakama) of the old
    # lanes and shrines.  Kits hold an outfit together: wafuku goes with wafuku, and a robe of it rules what is worn
    # with it (sole: zori, geta, tabi, a haori or a hairpin with a kimono - never sneakers or a baseball cap); geta,
    # zori, tabi socks and hakama are only put on over wafuku (needs).  "street" is the big hoodie, cargo trousers,
    # bucket hat and chunky sneakers look.  A kimono is drawn as a robe: wide hanging sleeves, the left panel crossed
    # over the right, an obi at the waist.
    "cloth_mask": G("Cloth Face Mask", "face", "u", ["modern", "practical", "shy"], cultures=("neo",), warmth=0.05, cover=("face",),
                    shape={"kind": "mask"}, pal="mask"),
    "round_frames": G("Round Frames", "face", "u", ["trendy", "creative", "bookish"], cultures=("neo",), wealth=(1, 4),
                      shape={"kind": "glasses", "frame": "round"}, pal="dark"),
    "yukata": G("Yukata", "outer_top", "u", ["traditional", "casual", "cheerful"], cultures=("neo",), warmth=0.05, formality=0.4,
                cover=ROBE, kit="wafuku", sole=True, season="summer",
                shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "neck": "cross", "obi": "bow", "skirt": "tight"},
                pattern=("solid", "floral", "floral", "dots"), pal="yukata"),
    "kimono": G("Silk Kimono", "outer_top", "f", ["traditional", "elegant", "formal"], cultures=("neo",), wealth=(2, 4), warmth=0.45,
                formality=0.95, cover=ROBE, kit="wafuku", sole=True,
                shape={"kind": "robe", "sleeve": "wide", "length": "floor", "neck": "cross", "obi": "taiko", "skirt": "tight"},
                pattern=("solid", "floral"), pal="kimono"),
    "montsuki": G("Montsuki and Hakama", "outer_top", "m", ["traditional", "formal", "aristocratic"], cultures=("neo",), wealth=(2, 4),
                  warmth=0.45, formality=0.95, cover=ROBE, kit="wafuku", sole=True,
                  shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "neck": "cross", "obi": "band", "crest": True,
                         "lower": "hakama", "lower_col": "#5c5c66"}, pal="haori"),
    "kosode_top": G("Kosode Top", "outer_top", "u", ["traditional", "disciplined", "humble"], cultures=("neo",), warmth=0.3, formality=0.5,
                    cover=T_LONG, kit="wafuku", shape={"kind": "shirt", "sleeve": "long", "neck": "cross", "length": "hip"}, pal="yukata"),
    "jinbei_top": G("Jinbei Top", "outer_top", "u", ["casual", "traditional", "cozy"], cultures=("neo",), warmth=0.08, formality=0.15,
                    cover=T_SHORT, kit="wafuku", season="summer", shape={"kind": "shirt", "sleeve": "short", "neck": "cross", "length": "hip", "ties": True},
                    pattern=("solid", "stripes", "woven"), pal="indigo"),
    "sailor_top": G("Sailor Blouse", "outer_top", "f", ["preppy", "neat", "quaint"], cultures=("neo",), wealth=(0, 3), formality=0.5,
                    cover=T_LONG, kit="sailor", shape={"kind": "shirt", "sleeve": "long", "neck": "sailor", "length": "waist", "bow": True},
                    pal="white"),
    "oversized_hoodie": G("Oversized Hoodie", "outer_top", "u", ["casual", "trendy", "comfortable"], cultures=("neo",), warmth=0.6,
                          cover=T_LONG + ("pelvis", "buttocks"), kit="street",
                          shape={"kind": "sweater", "sleeve": "long", "neck": "hood", "pocket": True, "length": "thigh"},
                          pattern=("solid", "print"), pal="street"),
    "hakama": G("Hakama", "outer_bottom", "u", ["traditional", "disciplined", "formal"], cultures=("neo",), wealth=(1, 4), warmth=0.35,
                formality=0.75, cover=LEGS, kit="wafuku", needs="wafuku",
                shape={"kind": "skirt", "length": "ankle", "fit": "pleated", "hakama": True}, pattern=("solid", "stripes"), pal="hakama"),
    "cargo_trousers": G("Cargo Trousers", "outer_bottom", "u", ["casual", "practical", "trendy"], cultures=("neo",), warmth=0.4, cover=LEGS,
                        kit="street", shape={"kind": "pants", "length": "full", "fit": "loose", "cargo": True}, pal="cargo"),
    "wide_pants": G("Wide Trousers", "outer_bottom", "u", ["trendy", "comfortable", "modern"], cultures=("neo",), warmth=0.3, cover=LEGS,
                    shape={"kind": "pants", "fit": "wide", "length": "ankle"}, pal="street"),
    "jinbei_shorts": G("Jinbei Shorts", "outer_bottom", "u", ["casual", "traditional", "cozy"], cultures=("neo",), warmth=0.08,
                       cover=("pelvis", "buttocks", "thighs"), kit="wafuku", needs="wafuku", season="summer",
                       shape={"kind": "pants", "length": "knee", "fit": "loose"}, pattern=("solid", "stripes", "woven"), pal="indigo"),
    "tabi_socks": G("Tabi Socks", "feet_inner", "u", ["traditional", "neat", "modest"], cultures=("neo",), cover=("feet",), kit="wafuku",
                    needs="wafuku", shape={"kind": "socks", "height": "ankle", "tabi": True}, pal="white"),
    "geta": G("Geta", "feet_outer", "u", ["traditional", "cheerful", "casual"], cultures=("neo",), warmth=0.0, cover=("feet",), kit="wafuku",
              needs="wafuku", shape={"kind": "sandals", "style": "geta"}, pal="geta"),
    "zori": G("Zori Sandals", "feet_outer", "u", ["traditional", "elegant", "formal"], cultures=("neo",), wealth=(1, 4), formality=0.75,
              cover=("feet",), kit="wafuku", needs="wafuku", shape={"kind": "sandals", "style": "zori"}, pal="zori"),
    "chunky_sneakers": G("Chunky Sneakers", "feet_outer", "u", ["trendy", "cool", "sporty"], cultures=("neo",), wealth=(1, 4), cover=("feet",),
                         kit="street", shape={"kind": "shoes", "style": "sneaker", "chunky": True}, pal="street"),
    "bucket_hat": G("Bucket Hat", "hat", "u", ["casual", "trendy", "cool"], cultures=("neo",), warmth=0.15, kit="street",
                    shape={"kind": "hat", "style": "bucket"}, pattern=("solid", "plaid"), pal="street"),
    "kanzashi": G("Kanzashi Hairpin", "hat", "f", ["traditional", "elegant", "romantic"], cultures=("neo",), wealth=(1, 4), warmth=0.0,
                  formality=0.7, kit="wafuku", needs="wafuku", shape={"kind": "hat", "style": "kanzashi"}, pal="kanzashi"),
    "haori": G("Haori Jacket", "jacket", "u", ["traditional", "elegant", "refined"], cultures=("neo",), wealth=(1, 4), warmth=0.4,
               formality=0.7, cover=T_LONG + ("thighs",), kit="wafuku",
               shape={"kind": "coat", "length": "thigh", "sleeve": "wide", "ties": True}, pattern=("solid", "woven"), pal="haori"),
    "hanten": G("Padded Hanten", "jacket", "u", ["cozy", "traditional", "comfortable"], cultures=("neo",), warmth=0.85, formality=0.1,
                cover=T_LONG, kit="wafuku", season="winter", shape={"kind": "coat", "quilted": True, "collar_band": True},
                pattern=("solid", "woven"),
                pal="indigo"),
    "bomber_jacket": G("Bomber Jacket", "jacket", "u", ["cool", "trendy", "rebellious"], cultures=("neo",), warmth=0.55, cover=T_LONG,
                       kit="street", shape={"kind": "jacket", "style": "bomber", "zip": True}, pal="bomber"),
    "puffer_jacket": G("Puffer Jacket", "jacket", "u", ["cozy", "modern", "practical"], cultures=("neo",), warmth=0.95, cover=T_LONG + ("neck",),
                       kit="street", shape={"kind": "jacket", "style": "puffer", "zip": True}, pal="street"),
    "school_blazer": G("School Blazer", "jacket", "u", ["preppy", "neat", "disciplined"], cultures=("neo",), warmth=0.4, formality=0.7,
                       cover=T_LONG, kit="blazer", shape={"kind": "jacket", "style": "blazer", "lapels": True, "buttons": True, "emblem": True},
                       pal="school"),
    # work clothes of the Prefectures' trades (uniform: only for the trade, and only at work)
    "shrine_vestments": G("Shrine Vestments", "outer_top", "m", ["spiritual", "traditional", "disciplined"], ("priest",), cultures=("neo",),
                          warmth=0.35, formality=0.85, cover=ROBE, kit="wafuku", sole=True, uniform=True,
                          shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "neck": "cross", "obi": "band", "lower": "hakama",
                                 "lower_col": "#7088c8"}, pal="white"),
    "miko_vestments": G("Shrine Maiden's Vestments", "outer_top", "f", ["spiritual", "traditional", "modest"], ("priest",), cultures=("neo",),
                        warmth=0.35, formality=0.85, cover=ROBE, kit="wafuku", sole=True, uniform=True,
                        shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "neck": "cross", "obi": "band", "lower": "hakama",
                               "lower_col": "#c42a2a"}, pal="white"),
    "eboshi": G("Eboshi Cap", "hat", "m", ["spiritual", "traditional"], ("priest",), cultures=("neo",), formality=0.9, kit="wafuku", uniform=True,
                shape={"kind": "hat", "style": "eboshi"}, pal="dark"),
    "samue_top": G("Samue Work Top", "outer_top", "u", ["practical", "humble", "traditional"],
                   ("noodle_chef", "cook", "potter", "carpenter", "weaver", "dyer", "tailor", "clothier", "printer", "jeweler", "fletcher",
                    "chandler", "tinkerer", "glassblower", "brewer", "blacksmith", "armorer", "gunsmith", "tanner", "scribe"), cultures=("neo",),
                   warmth=0.3, formality=0.3, cover=T_LONG, kit="wafuku",
                   shape={"kind": "shirt", "sleeve": "long", "neck": "cross", "length": "hip", "ties": True}, pal="indigo"),
    "samue_trousers": G("Samue Trousers", "outer_bottom", "u", ["practical", "humble", "traditional"],
                        ("noodle_chef", "cook", "potter", "carpenter", "weaver", "dyer", "tailor", "clothier", "printer", "jeweler", "fletcher",
                         "chandler", "tinkerer", "glassblower", "brewer", "blacksmith", "armorer", "gunsmith", "tanner", "scribe"),
                        cultures=("neo",), warmth=0.3, cover=LEGS, kit="wafuku",
                        shape={"kind": "pants", "length": "full", "fit": "loose", "gathered": True}, pal="indigo"),
    "kappogi": G("Kappogi Smock", "outer_top", "u", ["practical", "clean", "humble"], ("butcher", "cheesemaker", "fishmonger", "barber"),
                 cultures=("neo",), warmth=0.25, formality=0.3, cover=T_LONG + ("pelvis",),
                 shape={"kind": "tunic", "sleeve": "long", "neck": "cross", "length": "hip"}, pal="white"),
    "tobi_shirt": G("Tobi Work Shirt", "outer_top", "u", ["practical", "rough", "working"], ("builder", "laborer", "mason", "miner", "lumberjack"),
                    cultures=("neo",), warmth=0.35, cover=T_LONG, shape={"kind": "shirt", "sleeve": "long", "neck": "stand", "length": "hip"},
                    pal="tobi"),
    "office_shirt": G("Office Shirt and Tie", "outer_top", "u", ["professional", "neat", "modern"],
                      ("stockbroker", "pawnbroker", "clerk", "executive", "banker", "curator", "teacher", "librarian"), cultures=("neo",),
                      formality=0.75, cover=T_LONG, shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True, "tie": True},
                      pal="white"),
    "business_suit": G("Business Suit Jacket", "jacket", "u", ["professional", "neat", "modern"],
                       ("stockbroker", "clerk", "executive", "banker", "merchant", "curator", "pawnbroker"), cultures=("neo",), wealth=(1, 4),
                       warmth=0.4, formality=0.9, cover=T_LONG, shape={"kind": "jacket", "style": "suit", "lapels": True}, pal="suit"),
    "office_slacks": G("Office Slacks", "outer_bottom", "u", ["professional", "neat", "formal"],
                       ("stockbroker", "clerk", "executive", "banker", "merchant", "curator", "pawnbroker", "teacher", "librarian"),
                       cultures=("neo",), formality=0.75, cover=LEGS, shape={"kind": "pants", "length": "full", "fit": "regular", "crease": True},
                       pal="suit"),
    "patrol_jacket": G("Patrol Jacket", "jacket", "u", ["disciplined", "lawful", "practical"], ("guard", "soldier"), cultures=("neo",),
                       warmth=0.45, formality=0.7, cover=T_LONG, uniform=True,
                       shape={"kind": "jacket", "style": "patrol", "zip": True, "badge": True}, pal="police"),
    "hachimaki": G("Hachimaki Headband", "hat", "u", ["hardworking", "disciplined", "working"],
                   ("noodle_chef", "fisher", "fishmonger", "builder", "laborer", "cook"), cultures=("neo",),
                   shape={"kind": "hat", "style": "headband"}, pal="white"),
    "maekake": G("Maekake Apron", "jacket", "u", ["practical", "working", "traditional"],
                 ("noodle_chef", "barista", "cook", "brewer", "fishmonger", "grocer", "florist", "cheesemaker", "butcher", "miller", "barkeep",
                  "baker"), cultures=("neo",), cover=("pelvis", "thighs"), shape={"kind": "apron", "waist": True, "crest": True}, pal="indigo"),
    "noragi": G("Noragi Field Jacket", "outer_top", "u", ["rustic", "practical", "humble"],
                ("farmer", "shepherd", "beekeeper", "florist", "animal_trainer", "lumberjack", "hunter", "fisher", "miller"), cultures=("neo",),
                warmth=0.35, cover=T_LONG, shape={"kind": "shirt", "sleeve": "long", "neck": "cross", "length": "hip"}, pattern=("sashiko",),
                pal="indigo"),
    "monpe": G("Monpe Trousers", "outer_bottom", "u", ["rustic", "practical", "humble"],
               ("farmer", "shepherd", "beekeeper", "florist", "animal_trainer", "miller", "fisher"), cultures=("neo",), warmth=0.35, cover=LEGS,
               shape={"kind": "pants", "length": "full", "fit": "loose", "gathered": True}, pattern=("solid", "stripes", "woven"), pal="indigo"),
    "tobi_trousers": G("Tobi Trousers", "outer_bottom", "u", ["practical", "rough", "rugged"],
                       ("builder", "laborer", "mason", "carpenter", "miner", "lumberjack"), cultures=("neo",), warmth=0.4, cover=LEGS,
                       shape={"kind": "pants", "length": "full", "fit": "wide", "gathered": True}, pal="tobi"),
    "jika_tabi": G("Jika-tabi Boots", "feet_outer", "u", ["practical", "rugged", "traditional"],
                   ("builder", "laborer", "mason", "carpenter", "farmer", "fisher", "lumberjack", "miner", "shepherd"), cultures=("neo",),
                   warmth=0.3, cover=("feet", "shins"), shape={"kind": "boots", "height": "calf", "tabi": True}, pal="dark"),
    "happi_coat": G("Happi Coat", "jacket", "u", ["cheerful", "outgoing", "traditional"],
                    ("merchant", "pawnbroker", "fishmonger", "grocer", "musician", "arcade_keeper"), cultures=("neo",), warmth=0.25,
                    formality=0.3, cover=T_LONG, shape={"kind": "coat", "length": "thigh", "collar_band": True, "crest": "back"},
                    pattern=("solid", "stripes"), pal="happi"),
    "cafe_shirt": G("Café Shirt", "outer_top", "u", ["neat", "casual", "creative"], ("barista",), cultures=("neo",), formality=0.45,
                    cover=T_LONG, shape={"kind": "shirt", "sleeve": "long", "neck": "collar", "buttons": True, "rolled": True}, pal="cafe"),
    "store_uniform": G("Store Uniform", "outer_top", "u", ["neat", "practical", "casual", "cheerful"], ("cashier", "grocer"), cultures=("neo",),
                       formality=0.45, cover=T_SHORT, uniform=True,
                       shape={"kind": "shirt", "sleeve": "short", "neck": "collar", "buttons": True, "length": "hip", "badge": True},
                       pattern=("stripes",), pal="konbini"),
    "arcade_shirt": G("Arcade Staff Shirt", "outer_top", "u", ["casual", "cool", "cheerful"], ("arcade_keeper",), cultures=("neo",),
                      formality=0.3, cover=T_SHORT, uniform=True,
                      shape={"kind": "tee", "sleeve": "short", "neck": "collar", "length": "hip", "badge": True, "trim": "neon"}, pal="neon"),
    "utility_vest": G("Utility Vest", "jacket", "u", ["practical", "outdoorsy", "rugged"], ("explorer", "hunter", "fisher"), cultures=("neo",),
                      warmth=0.25, cover=TOP, shape={"kind": "jacket", "style": "utility", "sleeveless": True, "pockets": True, "zip": True},
                      pal="cargo"),
    "patrol_cap": G("Patrol Cap", "hat", "u", ["disciplined", "lawful"], ("guard", "soldier"), cultures=("neo",), formality=0.6, uniform=True,
                    shape={"kind": "hat", "style": "peaked", "badge": True}, pal="police"),
    "nemaki": G("Sleeping Yukata", "outer_top", "u", ["cozy", "traditional", "comfortable"], cultures=("neo",), warmth=0.3, formality=0.0,
                cover=ROBE, shape={"kind": "robe", "sleeve": "long", "length": "ankle", "neck": "cross", "obi": "band", "skirt": "tight"},
                pattern=("solid", "stripes", "dots"), pal="yukata", ctx="sleep"),
    # --- generation 2: the Elder Remnant ------------------------------------------------------------------
    # Keepers of a lost age in hidden valleys: long robes of deep blue and teal trimmed with gold, waist sashes,
    # layered tabards, hooded cloaks, soft boots and jade.  They wear nothing of the modern world but a few timeless
    # basics (CULTURE_DRESS), and every trade has robes or work clothes of its own, so the halls can tell a warden
    # from a lorekeeper at a glance.
    "crystal_lenses": G("Crystal Lenses", "face", "u", ["intellectual", "bookish", "refined"],
                        ("scribe", "librarian", "curator", "teacher", "alchemist", "jeweler"), cultures=("elder",),
                        shape={"kind": "glasses", "frame": "wire", "tint": "rune"}, pal="gold"),
    "elder_undertunic": G("Linen Undertunic", "inner_top", "u", ["plain", "modest", "practical"], cultures=("elder",), cover=T_SHORT,
                          shape={"kind": "tee", "sleeve": "short", "neck": "drawstring"}, pal="linen"),
    "elder_breastband": G("Silk Breastband", "inner_top", "f", ["plain", "practical", "modest"], cultures=("elder",), cover=("chest",),
                          shape={"kind": "wrap"}, pal="linen"),
    "elder_smallclothes": G("Linen Smallclothes", "inner_bottom", "u", ["plain", "practical", "modest"], cultures=("elder",),
                            cover=("pelvis", "buttocks"), shape={"kind": "boxers"}, pal="linen"),
    "elder_homespun_robe": G("Homespun Robe", "outer_top", "u", ["humble", "plain", "destitute"], cultures=("elder",), wealth=(0, 1),
                             warmth=0.45, formality=0.3, cover=ROBE, shape={"kind": "robe", "sleeve": "long", "length": "ankle", "sash": True},
                             pattern=("solid", "woven"), pal="elder_plain"),
    "elder_robe": G("Long Robe", "outer_top", "u", ["traditional", "modest", "neat"], cultures=("elder",), wealth=(1, 3), warmth=0.45,
                    formality=0.6, cover=ROBE, shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "trim": "gold", "sash": True},
                    pal="elder"),
    "elder_state_robe": G("Robe of the Halls", "outer_top", "u", ["elegant", "formal", "regal"], ("noble",), cultures=("elder",),
                          wealth=(3, 4), warmth=0.5, formality=0.95, cover=ROBE,
                          shape={"kind": "robe", "sleeve": "wide", "length": "floor", "trim": "gold", "clasp": "jade", "sash": True},
                          pattern=("solid", "woven"), pal="elder_rich"),
    "elder_gown": G("Gown of the Halls", "outer_top", "f", ["elegant", "romantic", "refined"], cultures=("elder",), wealth=(2, 4), warmth=0.4,
                    formality=0.85, cover=ROBE,
                    shape={"kind": "dress", "sleeve": "wide", "length": "floor", "skirt": "full", "neck": "v", "trim": "gold"},
                    pal="elder_rich"),
    "elder_winter_robe": G("Quilted Robe", "outer_top", "u", ["cozy", "traditional", "rugged"], cultures=("elder",), warmth=0.85,
                           formality=0.4, cover=ROBE + ("neck",),
                           shape={"kind": "robe", "sleeve": "long", "length": "ankle", "neck": "stand", "trim": "teal", "sash": True},
                           pattern=("quilt",), pal="elder"),
    "elder_tunic": G("Long Tunic", "outer_top", "u", ["traditional", "practical", "casual"], cultures=("elder",), wealth=(0, 3), warmth=0.35,
                     formality=0.35, cover=T_LONG + ("pelvis", "buttocks"),
                     shape={"kind": "tunic", "sleeve": "long", "length": "thigh", "belt": True, "trim": "teal"}, pal="elder"),
    "elder_trousers": G("Wrapped Trousers", "outer_bottom", "u", ["practical", "traditional", "outdoorsy"], cultures=("elder",), warmth=0.4,
                        cover=LEGS, shape={"kind": "pants", "length": "full", "fit": "loose", "wraps": True}, pal="elder_plain"),
    "elder_skirt": G("Long Wrap Skirt", "outer_bottom", "f", ["modest", "traditional", "elegant"], cultures=("elder",), warmth=0.3, cover=LEGS,
                     shape={"kind": "skirt", "length": "ankle", "fit": "wrap", "trim": "gold"}, pal="elder"),
    "elder_leggings": G("Quilted Leggings", "outer_bottom", "u", ["outdoorsy", "cozy", "rugged"], cultures=("elder",), warmth=0.75, cover=LEGS,
                        shape={"kind": "pants", "length": "full", "fit": "regular"}, pattern=("quilt",), pal="elder_plain"),
    "elder_hose": G("Linen Hose", "feet_inner", "u", ["plain", "traditional", "modest"], cultures=("elder",), warmth=0.15, cover=("feet", "shins"),
                    shape={"kind": "socks", "height": "calf"}, pal="linen"),
    "elder_leg_wraps": G("Wool Leg Wraps", "feet_inner", "u", ["rugged", "outdoorsy", "cozy"], cultures=("elder",), warmth=0.5,
                         cover=("feet", "shins"), shape={"kind": "wraps", "height": "knee"}, pal="elder_plain"),
    "elder_soft_boots": G("Soft Boots", "feet_outer", "u", ["traditional", "practical", "natural"], cultures=("elder",), warmth=0.35,
                          cover=("feet", "shins"), shape={"kind": "boots", "height": "calf"}, pal="elder_leather"),
    "elder_slippers": G("Embroidered Slippers", "feet_outer", "u", ["elegant", "refined", "formal"], cultures=("elder",), wealth=(2, 4),
                        formality=0.75, cover=("feet",), shape={"kind": "shoes", "style": "flat", "trim": "gold"}, pal="elder_rich"),
    "jade_circlet": G("Jade Circlet", "hat", "u", ["regal", "elegant", "refined"], cultures=("elder",), wealth=(2, 4), formality=0.85,
                      shape={"kind": "hat", "style": "circlet", "gem": "jade"}, pal="gold"),
    "gold_diadem": G("Gold Diadem", "hat", "u", ["regal", "aristocratic"], ("noble",), cultures=("elder",), wealth=(3, 4),
                     formality=1.0, shape={"kind": "hat", "style": "diadem", "gem": "rune"}, pal="gold"),
    "mountain_hood": G("Mountain Hood", "hat", "u", ["outdoorsy", "rugged", "cozy"], cultures=("elder",), warmth=0.7,
                       shape={"kind": "hat", "style": "hood"}, pal="elder_plain"),
    "elder_hooded_cloak": G("Hooded Cloak", "jacket", "u", ["traditional", "secretive", "outdoorsy"], cultures=("elder",), warmth=0.6,
                            cover=("back", "upper_arms", "neck"), shape={"kind": "cloak", "hood": True, "trim": "teal"}, pal="elder"),
    "elder_mountain_cloak": G("Mountain Cloak", "jacket", "u", ["rugged", "outdoorsy", "cozy"], cultures=("elder",), warmth=0.95,
                              cover=("back", "upper_arms", "neck"), shape={"kind": "cloak", "fur": True, "hood": True}, pal="elder_plain"),
    "elder_tabard": G("Layered Tabard", "jacket", "u", ["traditional", "proud", "neat"], cultures=("elder",), wealth=(1, 4), warmth=0.15,
                      formality=0.7, cover=("chest", "abdomen", "back"), shape={"kind": "tabard", "trim": "gold", "layered": True}, pal="elder"),
    "elder_mantle": G("Gold-Trimmed Mantle", "jacket", "u", ["regal", "aristocratic", "proud"], ("noble",), cultures=("elder",),
                      wealth=(3, 4), warmth=0.6, formality=1.0, cover=("back", "upper_arms"), shape={"kind": "cloak", "trim": "gold"},
                      pal="elder_rich"),
    "elder_sleeping_robe": G("Sleeping Robe", "outer_top", "u", ["cozy", "plain", "modest"], cultures=("elder",), warmth=0.35, formality=0.0,
                             cover=ROBE, shape={"kind": "robe", "sleeve": "long", "length": "ankle", "sash": True}, pal="linen", ctx="sleep"),
    # work clothes of the Remnant
    "keeper_vestments": G("Keeper's Vestments", "outer_top", "u", ["spiritual", "traditional", "pious"], ("priest",), cultures=("elder",),
                          warmth=0.45, formality=0.95, cover=ROBE, uniform=True,
                          shape={"kind": "robe", "sleeve": "wide", "length": "floor", "trim": "gold", "stole": True, "rune": True, "hood": True},
                          pal="keeper"),
    "keeper_cowl": G("Keeper's Cowl", "hat", "u", ["spiritual", "humble", "secretive"], ("priest",), cultures=("elder",), warmth=0.4,
                     uniform=True, shape={"kind": "hat", "style": "hood"}, pal="keeper"),
    "warden_scale_coat": G("Warden's Scale Coat", "outer_top", "u", ["martial", "disciplined", "lawful"], ("guard", "soldier"),
                           cultures=("elder",), warmth=0.35, formality=0.7, cover=T_LONG + ("pelvis", "buttocks", "thighs"), uniform=True,
                           shape={"kind": "tunic", "sleeve": "long", "length": "thigh", "belt": True, "trim": "gold"}, pattern=("scale",),
                           pal="jade", icon="armor"),
    "warden_helm": G("Warden's Helm", "hat", "u", ["martial", "disciplined", "lawful"], ("guard", "soldier"), cultures=("elder",), uniform=True,
                     shape={"kind": "hat", "style": "helmet", "crest": True}, pal="jade", icon="helmet"),
    "warden_tabard": G("Warden's Tabard", "jacket", "u", ["lawful", "disciplined", "proud"], ("guard", "soldier"), cultures=("elder",),
                       cover=("chest", "abdomen", "back"), formality=0.75, uniform=True,
                       shape={"kind": "tabard", "trim": "gold", "emblem": "rune"}, pal="elder"),
    "lorekeeper_robe": G("Lorekeeper's Robe", "outer_top", "u", ["intellectual", "bookish", "traditional"],
                         ("scribe", "librarian", "teacher", "curator", "clerk", "printer", "musician"), cultures=("elder",), warmth=0.45,
                         formality=0.75, cover=ROBE, uniform=True,
                         shape={"kind": "robe", "sleeve": "wide", "length": "ankle", "trim": "silver", "stole": True}, pal="elder_rich"),
    "healer_robe": G("Healer's Robe", "outer_top", "u", ["kind", "clean", "spiritual"], ("doctor", "alchemist", "barber"), cultures=("elder",),
                     warmth=0.4, formality=0.7, cover=ROBE, uniform=True,
                     shape={"kind": "robe", "sleeve": "long", "length": "ankle", "trim": "teal", "sash": True}, pal="elder_pale"),
    "steward_robe": G("Steward's Robe", "outer_top", "u", ["professional", "neat", "proud"],
                      ("merchant", "banker", "stockbroker", "executive", "pawnbroker", "cashier", "arcade_keeper", "clothier"),
                      cultures=("elder",), warmth=0.45, formality=0.8, cover=ROBE, uniform=True,
                      shape={"kind": "robe", "sleeve": "long", "length": "ankle", "trim": "gold", "clasp": "jade", "buttons": True}, pal="elder"),
    "sash_of_office": G("Sash of Office", "jacket", "u", ["proud", "formal", "lawful"], ("clerk", "banker", "executive", "stockbroker", "merchant",
                                                                                     "noble"),
                        cultures=("elder",), wealth=(1, 4), warmth=0.0, formality=0.8, cover=(), uniform=True,
                        shape={"kind": "sash", "gem": "jade"}, pal="elder_sash"),
    "artisan_smock": G("Artisan's Smock", "outer_top", "u", ["practical", "hardworking", "creative"],
                       ("blacksmith", "armorer", "gunsmith", "carpenter", "potter", "glassblower", "jeweler", "tinkerer", "weaver", "tailor",
                        "dyer", "tanner", "chandler", "fletcher"), cultures=("elder",), warmth=0.3, cover=T_LONG + ("pelvis",),
                       shape={"kind": "tunic", "sleeve": "long", "rolled": True, "length": "hip", "belt": True}, pal="elder_work"),
    "hearthkeeper_tunic": G("Hearthkeeper's Tunic", "outer_top", "u", ["practical", "clean", "cheerful"],
                            ("cook", "baker", "butcher", "cheesemaker", "barkeep", "brewer", "noodle_chef", "barista", "fishmonger", "grocer",
                             "miller"), cultures=("elder",), warmth=0.25, cover=T_SHORT + ("pelvis",),
                            shape={"kind": "tunic", "sleeve": "short", "length": "hip", "belt": True, "trim": "teal"}, pal="linen"),
    "delver_jerkin": G("Delver's Jerkin", "outer_top", "u", ["rugged", "practical", "rough"],
                       ("miner", "mason", "builder", "laborer", "lumberjack"), cultures=("elder",), warmth=0.45, cover=T_SHORT + ("pelvis",),
                       shape={"kind": "tunic", "sleeve": "short", "length": "hip", "belt": True}, pattern=("solid", "woven"),
                       pal="elder_leather"),
    "delver_cap": G("Delver's Cap", "hat", "u", ["rugged", "practical"], ("miner", "mason", "builder", "laborer", "lumberjack"),
                    cultures=("elder",), warmth=0.3, uniform=True, shape={"kind": "hat", "style": "cap"}, pal="elder_leather"),
    "hearth_coif": G("Hearthkeeper's Coif", "hat", "u", ["practical", "clean"],
                     ("cook", "baker", "butcher", "cheesemaker", "brewer", "noodle_chef", "barista", "miller"), cultures=("elder",),
                     uniform=True, shape={"kind": "hat", "style": "scarf"}, pal="linen"),
    "terrace_smock": G("Terrace Smock", "outer_top", "u", ["rustic", "practical", "outdoorsy"],
                       ("farmer", "shepherd", "beekeeper", "florist", "animal_trainer"), cultures=("elder",), warmth=0.35,
                       cover=T_LONG + ("pelvis", "buttocks", "thighs"), shape={"kind": "tunic", "sleeve": "long", "length": "thigh", "belt": True},
                       pal="elder_plain"),
    "pathfinder_tunic": G("Pathfinder's Tunic", "outer_top", "u", ["outdoorsy", "rugged", "adventurous"], ("explorer", "hunter", "fisher"),
                          cultures=("elder",), warmth=0.5, cover=T_LONG + ("pelvis", "buttocks"),
                          shape={"kind": "tunic", "sleeve": "long", "length": "thigh", "belt": True, "neck": "laced"}, pal="elder_moss"),
    "mountain_boots": G("Mountain Boots", "feet_outer", "u", ["rugged", "outdoorsy", "practical"],
                        ("explorer", "hunter", "miner", "mason", "builder", "lumberjack", "shepherd", "guard", "soldier", "farmer", "laborer",
                         "fisher"), cultures=("elder",), warmth=0.6, cover=("feet", "shins"),
                        shape={"kind": "boots", "height": "mid", "laces": True, "fur": True}, pal="elder_leather"),
    # --- a baby's things ------------------------------------------------------------------------------------------
    # soft leggings under the older peoples' newborns' little tunic (only newborn_outfit hands them out: ctx keeps them out
    # of every other outfit, shop and wardrobe, and a baby grows out of them - BABY_ONLY)
    "baby_leggings": G("Baby Leggings", "outer_bottom", "u", ["cozy", "plain"], warmth=0.3, formality=0.0,
                       cover=("pelvis", "buttocks", "thighs", "shins"), shape={"kind": "pants", "length": "full", "fit": "regular"},
                       pal="pastel", ctx="baby"),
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


# Peoples with a dress code of their own.  The older peoples only frown on another people's clothes (-3 in the scoring);
# the generation-2 peoples keep to theirs both ways: what is made only for them is never worn by anyone else, and they
# never wear what is made for another people.
#   own           keep to their own dress (both ways, as above)
#   avoid         shared garments (made for no people in particular) they still never wear
#   basics        if given, the only shared garments they wear: the Elder Remnant, apart from the modern world for
#                 an age, keep a few timeless things (aprons, a straw hat, a gold circlet, spectacles, goggles)
#   face, hat, jacket          extra drive to put on a face piece (masks, round frames), a hat or a jacket layer
#   work_hats, work_jackets    trades whose working clothes include a hat / a jacket layer (headbands, aprons, tabards)
CULTURE_DRESS = {
    "neo": {"own": True, "avoid": {"guard_tabard", "cassock", "robe", "noble_mantle", "crown_circlet", "monocle", "eyepatch", "hood",
                                   "eyeshade_visor"},
            "face": 0.12, "hat": 0.1, "work_hats": {"noodle_chef", "priest", "fisher", "fishmonger", "laborer"},
            "work_jackets": {"barista", "noodle_chef", "grocer", "fishmonger", "florist", "explorer", "merchant", "pawnbroker",
                             "arcade_keeper", "stockbroker", "clerk", "builder", "miller"}},
    "elder": {"own": True, "basics": {"apron", "smith_apron", "striped_apron", "straw_hat", "crown_circlet", "spectacles", "goggles"},
              "hat": 0.15, "jacket": 0.35, "work_hats": {"priest"}, "work_jackets": {"noble", "clerk", "merchant", "stockbroker", "soldier"}},
}
OWN_DRESS = {c for c, d in CULTURE_DRESS.items() if d.get("own")}
# the slots a "sole" garment rules (see G): what is worn with a kimono
SOLE_SLOTS = ("feet_inner", "feet_outer", "hat", "jacket")
# trades that dress up for work: the only ones of the generation-2 peoples who wear their finest robe or gown to it
DRESSED_TRADES = {"noble", "executive", "musician", "merchant", "clothier", "curator", "priest"}


def fits_culture(key, t, culture):
    """Whether someone of this people would wear the garment at all (the scoring then weighs how well it suits them)."""
    cult = t["cult"]
    code = CULTURE_DRESS.get(culture)
    if cult is not None:
        if culture in cult:
            return True
        if code and code.get("own"):
            return False                          # they keep to their own dress
        return not set(cult) <= OWN_DRESS         # and nobody else wears what is made only for them
    if code is None:
        return True
    if "basics" in code:
        return key in code["basics"]
    return key not in code.get("avoid", ())


def _score(t, sex, tags, occ, culture, wealth_tier, season, work):
    if t["g"] != "u" and t["g"] != sex:
        return -1e9
    lo, hi = t["wealth"]
    if wealth_tier < lo - 0.5 or wealth_tier > hi + 1.5:
        return -1e9
    own = culture in OWN_DRESS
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
        elif own and t["formal"] >= 0.85 and t["shape"].get("kind") in ("robe", "dress") and occ not in DRESSED_TRADES:
            s -= 3.0                              # nobody keeps a stall or works a forge in their best kimono
    elif t["occ"] and (not work or own):
        s -= 1.0 if "formal" not in t["tags"] else 0.0      # (with no trade, another trade's clothes are no work clothes)
    warm_need = {"winter": 0.8, "autumn": 0.45, "spring": 0.35, "summer": 0.1}.get(season, 0.3)
    s -= abs(t["warmth"] - warm_need) * 1.2
    if t.get("season") == season:
        s += 0.4
    if wealth_tier <= 0.5 and "destitute" in t["tags"]:
        s += 2.0
    if wealth_tier >= 3 and t["formal"] > 0.7:
        s += 1.0
    return s


# garments that are for adults only; children's clothes are modest and plain
ADULT_ONLY = {"crop_top", "crop_hoodie", "off_shoulder_top", "mini_skirt", "pleated_mini", "denim_shorts", "cocktail_dress", "gown",
              "heels", "stockings", "thigh_highs", "lace_bra", "lace_panties", "scrap_harness", "bodice", "loincloth", "binding_wrap",
              "swim_bottoms", "silk_blouse", "pantsuit_blazer", "wide_trousers", "wrap_dress", "evening_suit", "leather_trousers",
              "breastplate", "smith_apron", "cassock", "fedora", "ankle_boots", "business_suit", "office_shirt"}
CHILD_INNER_TOPS = {"undershirt", "tank_undershirt", "camisole", "chemise", "thermal_top", "elder_undertunic"}
# school clothes: worn by children, teens and the youngest adults only
YOUTH_ONLY = {"sailor_top", "school_blazer"}
# a baby's things, worn until they grow into a small child's clothes at BABY_AGE (see grown_wardrobe)
BABY_ONLY = {"baby_leggings"}
BABY_AGE = 2.0


def age_ok(key, age):
    if key in YOUTH_ONLY and age >= 22:
        return False
    if key in BABY_ONLY and age >= BABY_AGE:
        return False
    if age >= 18:
        return True
    t = CLOTHES[key]
    if key in ADULT_ONLY or "flirtatious" in t["tags"]:
        return False
    if t["slot"] == "inner_top" and age < 13 and key not in CHILD_INNER_TOPS:
        return False
    return True


def wearable(inst, sex, age):
    """Whether someone may put this garment on at all: cut for their sex (or for anyone) and right for their age - no
    grown-up or flirtatious clothes on a child, no school clothes on a grown-up.  The rule the shop sells by, for every
    other way clothes reach someone too (lent, given, found, carried)."""
    t = template_of(inst)
    return bool(t) and t["g"] in ("u", sex) and age_ok(inst["k"].split(":", 1)[1], age)


def in_nightwear(outfit):
    """Whether the outfit is someone's nightwear (pyjamas, a nightgown, a sleeping robe or yukata, a dressing gown)."""
    return any((template_of(g) or {}).get("ctx") == "sleep" for g in (outfit or {}).values() if g)


def _kits(worn):
    return [x["kit"] for x in map(template_of, (worn or {}).values()) if x and x.get("kit")]


def _sole_kit(worn):
    """The kit a garment already on rules the rest of the outfit with (a kimono's: wafuku), or None."""
    for x in map(template_of, (worn or {}).values()):
        if x and x.get("sole"):
            return x["kit"]
    return None


def _harmony(t, kits):
    """Garments of one kit go together - a yukata with geta and tabi, a big hoodie with chunky sneakers: +1 for every
    garment of the same kit already chosen, -1.5 for every one of another kit.  Garments of no kit are neutral."""
    return sum(1.0 if k == t["kit"] else -1.5 for k in kits)


def layer_fits(outfit, g):
    """Whether garment g may go on over the rest of an outfit by the kit rules the generator dresses people by: with a
    sole garment on (a kimono), socks, shoes, hat and jacket of its own kit only (a haori, never a puffer or a cap), and
    a garment that needs a kit (tabi, geta, a kanzashi) only over that kit.  (The older peoples' clothes have no kits:
    anything goes on over them.)"""
    t = template_of(g)
    if not t:
        return False
    rest = {k: v for k, v in (outfit or {}).items() if k != t["slot"]}
    if t.get("needs") and t["needs"] not in _kits(rest):
        return False
    rule = _sole_kit(rest)
    return not (rule and t["slot"] in SOLE_SLOTS and t.get("kit") != rule)


def pick(slot, rng, sex, tags, occ, culture, wealth_tier, season="spring", work=False, exclude=(), ctx=None, age=30, worn=None):
    """The best-scoring garment for a slot (with some chance in it).  worn: what the outfit has so far (matching kits,
    and what a robe allows with it)."""
    best = []
    kits = _kits(worn)
    rule = _sole_kit(worn) if slot in SOLE_SLOTS else None
    for key, t in CLOTHES.items():
        if t["slot"] != slot or key in exclude or not age_ok(key, age):
            continue
        if t.get("ctx") and t["ctx"] != ctx:
            continue
        if not fits_culture(key, t, culture):
            continue
        if t.get("needs") and t["needs"] not in kits:
            continue
        if rule and t.get("kit") != rule:
            continue
        if t.get("uniform") and not (work and occ in t["occ"]):
            continue
        sc = _score(t, sex, tags, occ, culture, wealth_tier, season, work)
        if "kit" in t and sc > -1e8:
            sc += _harmony(t, kits)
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
    code = CULTURE_DRESS.get(culture) or {}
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
            key = pick(slot, rng, sex, tags, occ, culture, wealth_tier, season, work, age=age, worn=outfit)
        if key:
            outfit[slot] = garment(key, rng, q_for())
    # overalls cover the top: wear a shirt under them, not over
    # face: glasses by persona (intellectual/near-sighted) or work goggles; some peoples wear masks and frames for fashion
    if tags.get("intellectual", 0) + tags.get("bookish", 0) > 0.6 or tags.get("_myopia", 0) > 0.5 or rng.random() < 0.1 \
            or (code.get("face") and rng.random() < code["face"]):
        key = pick("face", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age, worn=outfit)
        if key:
            outfit["face"] = garment(key, rng, q_for())
    # optional 8th slot hat, and jacket layer
    hat_drive = tags.get("outdoorsy", 0) + tags.get("aristocratic", 0) + tags.get("rustic", 0) * 0.8 + (0.6 if season == "winter" else 0) \
        + code.get("hat", 0.0)
    if work and (occ in ("farmer", "guard", "soldier", "builder", "miner", "cook", "baker", "beekeeper", "shepherd")
                 or occ in code.get("work_hats", ())):
        hat_drive += 0.9
    if rng.random() < hat_drive * 0.5:
        key = pick("hat", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age, worn=outfit)
        if key:
            outfit["hat"] = garment(key, rng, q_for())
    jacket_drive = (0.9 if season == "winter" else 0.4 if season == "autumn" else 0.1) + tags.get("formal", 0) + tags.get("professional", 0) * 0.6 \
        + code.get("jacket", 0.0)
    if work and (occ in ("blacksmith", "baker", "butcher", "tanner", "cook", "potter", "glassblower", "brewer", "barkeep", "doctor",
                         "alchemist", "guard", "executive", "banker", "cheesemaker") or occ in code.get("work_jackets", ())):
        jacket_drive += 1.2
    if rng.random() < jacket_drive * 0.6:
        key = pick("jacket", rng, sex, tags, occ, culture, wealth_tier, season, work, age=age, worn=outfit)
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
    return {"work": work, "casual": casual, "extra": extra, "sleep": nightwear_set(rng, sex, age, wealth_tier, culture)}


def nightwear_set(rng, sex, age=30, wealth_tier=2, culture=None):
    """Pyjamas or a nightgown (and sometimes a dressing gown) to change into for bed - or what the person's people sleep
    in (a sleeping yukata in the Prefectures, a linen sleeping robe in the Remnant)."""
    sleep = {}

    def nightwear(slot):
        keys = [k for k, t in CLOTHES.items() if t.get("ctx") == "sleep" and t["slot"] == slot and t["g"] in ("u", sex) and age_ok(k, age)
                and fits_culture(k, t, culture)]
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


# a newborn's first clothes: a little top their people would dress a baby in, something over the legs and an under
# layer (top, legs, under; under None: briefs or panties) - decent, as the modesty rule sees it - until they grow into a
# small child's clothes of their people at BABY_AGE (grown_wardrobe)
NEWBORN = {"neo": ("jinbei_top", "jinbei_shorts", None), "elder": ("elder_tunic", "elder_leggings", "elder_smallclothes")}
NEWBORN_OTHERS = ("tunic", "baby_leggings", None)          # the older peoples
NEWBORN_TOPS = {v[0] for v in NEWBORN.values()} | {NEWBORN_OTHERS[0]}


def newborn_outfit(rng, sex, culture=None):
    top, legs, under = NEWBORN.get(culture, NEWBORN_OTHERS)
    return {"inner_bottom": garment(under or ("briefs" if sex == "m" else "panties"), rng, 1), "outer_top": garment(top, rng, 1),
            "outer_bottom": garment(legs, rng, 1)}


def is_newborn_set(o):
    """Whether an outfit is a newborn's first clothes (newborn_outfit, or an older version's): one of the little tops
    and no socks or shoes - which every outfit made for anyone else has."""
    top = o.get("outer_top") if isinstance(o, dict) else None
    return bool(top) and str(top.get("k", "")).split(":", 1)[-1] in NEWBORN_TOPS and "feet_inner" not in o and "feet_outer" not in o


def cover_newborn(d):
    """A baby born before newborns had anything over their legs wears a little top over underwear, which the modesty
    rule rightly calls half-dressed: what their people put over a baby's legs joins their newborn's clothes, and goes on
    if that is what they have on (the same for the same baby every time).  Returns True if the record changed."""
    wd = d.get("wardrobe") or {}
    bare = [o for o in (wd.get("work"), wd.get("casual")) if is_newborn_set(o) and "outer_bottom" not in o
            and CLOTHES.get(str(o["outer_top"].get("k", "")).split(":", 1)[-1], {}).get("shape", {}).get("kind") not in ("dress", "robe")]
    if not bare or d.get("corpse") or (d.get("body") or {}).get("alive") is False:
        return False
    g = garment(NEWBORN.get(d.get("culture"), NEWBORN_OTHERS)[1], random.Random(hash64(str(d.get("id", "")), "newborn legs")), 1)
    for o in bare:
        o["outer_bottom"] = g
    cur = d.get("outfit")
    if is_newborn_set(cur) and "outer_bottom" not in cur:
        cur["outer_bottom"] = g
    return True


def grown_wardrobe(d, age):
    """The wardrobe someone has grown into, or None while theirs still fits them: a newborn's first clothes are outgrown
    at BABY_AGE (clothes of their people for a small child then), and clothes no longer right for their age - school
    clothes on a grown-up, a baby's things - make way for a wardrobe that is.  The same for the same person at the same
    age every time."""
    wd = d.get("wardrobe") or {}
    if not wd:
        return None
    if is_newborn_set(wd.get("casual")):
        if age < BABY_AGE:
            return None
    else:
        stale = False
        for key in ("work", "casual", "sleep", "extra"):
            o = wd.get(key)
            for g in (o.values() if isinstance(o, dict) else o if isinstance(o, list) else ()):
                k = str((g or {}).get("k", "")).split(":", 1)[-1] if isinstance(g, dict) else ""
                if (k in YOUTH_ONLY or k in BABY_ONLY) and not age_ok(k, age):
                    stale = True
        if not stale:
            return None
    rng = random.Random(hash64(str(d.get("id", "")), "grown", int(age)))
    return wardrobe_for(rng, d.get("sex", "f"), d.get("tags") or {}, d.get("profession"), d.get("culture"), int(d.get("wealth_tier", 1)),
                        age=age)


# Version of the wardrobes the generation-2 peoples are dressed from.  Records made before they had clothes of
# their own (older saves: everyone in generic clothes) are dressed again, once, when they are first loaded.
DRESS_V = 2


def refresh_wardrobe(d):
    """Bring an older record of someone of the Neon Prefectures or the Elder Remnant up to date: a wardrobe of
    their people's clothes in place of the one made before there were any (the same for the same person every
    time).  What they have on changes too if it is one of their own outfits from the old wardrobe; clothes they
    were given, bought or found, or having next to nothing on, are left as they are (a newborn's own first clothes
    count as dressed).  A baby gets a newborn's clothes of their people only if that is what they had; a toddler
    dressed like any child gets a child's wardrobe.  The dead keep theirs.  Returns True if the record changed."""
    culture = d.get("culture")
    if culture not in OWN_DRESS or d.get("dress_v", 0) >= DRESS_V:
        return False
    d["dress_v"] = DRESS_V
    old = d.get("wardrobe")
    if not old or d.get("corpse") or (d.get("body") or {}).get("alive") is False:
        return True
    rng = random.Random(hash64(str(d.get("id", "")), "dress", DRESS_V))
    sex, age = d.get("sex", "f"), float(d.get("age", 30.0))
    if age < BABY_AGE and is_newborn_set(old.get("casual")):
        baby = newborn_outfit(rng, sex, culture)
        new = {"work": baby, "casual": dict(baby), "extra": []}
    else:
        new = wardrobe_for(rng, sex, d.get("tags") or {}, d.get("profession"), culture, int(d.get("wealth_tier", 1)), age=age)

    def seeds(o):
        return {g.get("seed") for g in (o.values() if isinstance(o, dict) else o or []) if isinstance(g, dict)}
    kept = seeds(old.get("work")) | seeds(old.get("casual")) | seeds(old.get("sleep")) | seeds(old.get("extra"))
    owned = kept | seeds(old.get("_day"))
    cur = d.get("outfit") or {}
    on = seeds(cur)
    if on and on <= owned and (modesty_state(cur) <= 0.2 or (is_newborn_set(cur) and is_newborn_set(old.get("casual")))):
        if on & seeds(old.get("sleep")) and new.get("sleep"):
            outfit = dict({k: v for k, v in new["casual"].items() if k in ("inner_top", "inner_bottom")}, **new["sleep"])
        else:
            outfit = dict(new["work"] if d.get("dressed_for") == "work" else new["casual"])
            if on & seeds(old.get("extra")):
                for g in new["extra"]:
                    if layer_fits(outfit, g):     # (a cap or a puffer never goes on over a kimono)
                        outfit[g["slot"]] = g
        d["outfit"] = outfit
    if old.get("_day"):                           # (the day clothes put away for the night)
        day = new["work"] if d.get("dressed_for") == "work" else new["casual"]
        new["_day"] = {k: v for k, v in day.items() if k not in ("inner_top", "inner_bottom")}
        for k, g in old["_day"].items():          # ... and what they were given or found, put away with them, is still theirs
            if isinstance(g, dict) and g.get("seed") not in kept:
                new["_day"][k] = g
    d["wardrobe"] = new
    return True


def client_templates():
    """Shape data the browser needs to paint garments."""
    return {k: {"slot": t["slot"], "shape": t["shape"], "name": t["name"], "icon": t["icon"], "g": t["g"]} for k, t in CLOTHES.items()}
