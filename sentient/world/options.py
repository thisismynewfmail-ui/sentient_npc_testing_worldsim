"""World options: what a new world is made of, chosen on the New World screen.

The terrain (and its shaping sliders), the age the world is set in, its settlements and the sites of the lost age.
Every option has a default that reproduces the worlds made before options existed, exactly: a world whose saved data
carries no options (or only defaults) is generated as it always was.  Options are saved with the world - in
world.json (meta "world_options"), in the map features ("opts", the ones the land and the chunks depend on) and in the
history ("opts") - so a reload regenerates it identically.

normalize(d) gives the full, valid set (unknown keys dropped, values clamped); map_opts / hist_opts the parts the world
map and the history need, without the defaults (an empty dict means "made as before").  SCHEMA describes every option
for the New World screen (sentient/app.py serves it at /api/world_options; web/js/menu.js builds the form from it).
"""
import math

GEN_OPTIONS_VERSION = 1

# ------------------------------------------------------------------------------------------------ terrain types
TERRAINS = [
    ("continents", "Continents", "Several continents and islands, long mountain chains, rivers draining to the sea (the classic world)."),
    ("pangaea", "Pangaea", "One great supercontinent ringed by ocean: dry deep interiors, inland seas, an old mountain spine."),
    ("archipelago", "Archipelago", "Hundreds of islands scattered over shallow seas - coasts everywhere, every town a harbour."),
    ("highlands", "Highlands", "High plateaus broken by escarpments, deep river valleys between them and the highest peaks."),
    ("canyonlands", "Canyonlands", "Red mesas and buttes, canyons with banded walls, badlands, hoodoos and natural stone arches."),
    ("fjords", "Fjords", "Glacial coasts cut by steep-walled sounds, mountains straight out of the sea, cold forests."),
    ("great_rivers", "Great Rivers", "Broad flat river plains, wide slow rivers with deltas, lakes and wetlands everywhere."),
    ("frozen", "Frozen World", "An ice age: ice sheets and glaciers, tundra and taiga, frozen seas, a thin green belt in the south."),
    ("tropical", "Tropical World", "Warm and wet from pole to pole: jungles, bamboo, savanna, swamps and palm-lined beaches."),
    ("volcanic_isles", "Volcanic Isles", "Islands raised by fire: smoking cones with lava in their craters, black rock and obsidian."),
]
TERRAIN_KEYS = [t[0] for t in TERRAINS]

# ------------------------------------------------------------------------------------------------ eras
ERAS = [
    ("mixed", "Mixed ages", "Every people at its own stage: thatch villages, iron towns, the towers of the Meridian and the "
                            "neon streets of the Prefectures side by side (the classic world)."),
    ("ancient", "Ancient", "Bronze and iron: great temples, palaces and walled villages, roads of beaten earth, torchlight, almost no machines."),
    ("medieval", "Medieval", "Castles, cathedrals, monasteries and market towns; torches and candles, cobbles in the richest streets."),
    ("renaissance", "Age of Sail", "Merchant cities and harbours, lighthouses, printing presses, banks, the first muskets."),
    ("industrial", "Industrial", "Factories, foundries and smoke, brick terraces, gas and electric light, telegraph and engines."),
    ("modern", "Modern (2026)", "Megacities of towers, asphalt and traffic lights, cafés, konbini and arcades, a phone in every pocket."),
    ("future", "Future", "Glass, steel and neon: high-tech cities lit all night, towers everywhere, the whole world connected."),
]
ERA_KEYS = [e[0] for e in ERAS]

# ------------------------------------------------------------------------------------------------ settlements, sites
SETTLEMENT_KINDS = [
    ("hamlet", "Hamlets"), ("village", "Villages"), ("town", "Towns"), ("city", "Cities"), ("metropolis", "Metropolises"),
    ("fortress", "Fortresses"), ("monastery", "Monasteries"), ("mining", "Mining towns"), ("fishing", "Fishing towns"),
    ("farm", "Farm towns"), ("industrial", "Industrial towns"), ("camp", "Camps"),
]
KIND_KEYS = [k[0] for k in SETTLEMENT_KINDS]
LOST_KINDS = [
    ("ancient_vault", "Vaults"), ("overgrown_temple", "Overgrown temples"), ("ziggurat", "Ziggurats"),
    ("mountain_gate", "Mountain gates"), ("stone_circle", "Stone circles"), ("dragon_shrine", "Dragon shrines"),
]
LOST_KEYS = [k[0] for k in LOST_KINDS]
STARTS = [
    ("town", "A town or village"), ("city", "A city"), ("village", "A village"), ("hamlet", "A hamlet"), ("farm", "A farm town"),
    ("fishing", "A fishing town"), ("mining", "A mining town"), ("fortress", "A fortress"), ("monastery", "A monastery"),
    ("capital", "A capital"), ("wilderness", "The wilderness (near a road)"), ("random", "Anywhere"),
]
START_KEYS = [s[0] for s in STARTS]

# ------------------------------------------------------------------------------------------------ sizes
# measured on a 4-core machine (see docs/worldgen.md, "Sizes"): creation time, peak memory, save size right after creation
SIZES = [
    {"size": 2048, "label": "Region", "secs": 14, "mem": 70, "disk": 13, "towns": "50-60"},
    {"size": 4096, "label": "Continent", "secs": 31, "mem": 130, "disk": 38, "towns": "about 150"},
    {"size": 8192, "label": "Vast lands", "secs": 44, "mem": 240, "disk": 83, "towns": "about 370"},
    {"size": 16384, "label": "Huge", "secs": 35, "mem": 280, "disk": 20, "towns": "about 800", "lazy": True},
    {"size": 32768, "label": "Immense", "secs": 60, "mem": 330, "disk": 31, "towns": "about 1700", "lazy": True},
]
SIZE_KEYS = [s["size"] for s in SIZES]
LAZY_SIZE = 16384          # from this size on, towns are surveyed and peopled when someone first comes near (see npcs.py)


def snap_size(v):
    """The nearest offered size (older clients send 2048 / 4096 / 8192)."""
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 4096
    if v < 3000:
        return 2048
    if v < 6000:
        return 4096
    if v < 12000:
        return 8192
    if v < 24000:
        return 16384
    return 32768


# ------------------------------------------------------------------------------------------------ defaults
SLIDERS = ("sea", "mountains", "rugged", "rivers", "climate", "biome_scale", "density")
DEFAULTS = {
    "terrain": "continents", "sea": 0.0, "mountains": 0.0, "rugged": 0.0, "rivers": 0.0, "climate": 0.0, "biome_scale": 0.0,
    "era": "mixed", "density": 0.0, "kinds": list(KIND_KEYS), "lost": 1.0, "lost_kinds": list(LOST_KEYS), "ruins": 1.0,
    "hidden": True,
}
# the options the world map (and so the chunk generator) depends on, and those the history depends on
MAP_KEYS = ("terrain", "sea", "mountains", "rugged", "rivers", "climate", "biome_scale", "density", "lost", "lost_kinds", "ruins")
HIST_KEYS = ("era", "density", "kinds", "ruins", "hidden")


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return round(max(lo, min(hi, v)), 3)


def _subset(v, keys, default):
    if v is None:
        return list(default)
    if isinstance(v, str):
        v = [x.strip() for x in v.split(",")]
    try:
        s = [k for k in keys if k in set(v)]
    except TypeError:
        return list(default)
    return s


def normalize(d):
    """A full, valid set of world options from whatever was sent or saved (missing or unknown -> default)."""
    d = d if isinstance(d, dict) else {}
    o = dict(DEFAULTS)
    t = d.get("terrain")
    o["terrain"] = t if t in TERRAIN_KEYS else DEFAULTS["terrain"]
    e = d.get("era")
    o["era"] = e if e in ERA_KEYS else DEFAULTS["era"]
    for k in SLIDERS:
        o[k] = _num(d.get(k), -1.0, 1.0, DEFAULTS[k])
    o["lost"] = _num(d.get("lost"), 0.0, 2.0, DEFAULTS["lost"])
    o["ruins"] = _num(d.get("ruins"), 0.0, 2.0, DEFAULTS["ruins"])
    o["kinds"] = _subset(d.get("kinds"), KIND_KEYS, DEFAULTS["kinds"])
    if not o["kinds"]:
        o["kinds"] = list(KIND_KEYS)             # (nothing chosen: every kind)
    o["lost_kinds"] = _subset(d.get("lost_kinds"), LOST_KEYS, DEFAULTS["lost_kinds"])
    h = d.get("hidden", DEFAULTS["hidden"])
    o["hidden"] = h if isinstance(h, bool) else str(h).lower() not in ("0", "false", "no", "off", "")
    return o


def _changed(o, keys):
    out = {}
    for k in keys:
        v = o.get(k, DEFAULTS[k])
        dv = DEFAULTS[k]
        if isinstance(dv, list):
            if sorted(v) != sorted(dv):
                out[k] = list(v)
        elif v != dv:
            out[k] = v
    return out


def map_opts(o):
    """The options the world map depends on, without defaults (empty: the map is made exactly as before options)."""
    return _changed(normalize(o), MAP_KEYS)


def hist_opts(o):
    """The options the history depends on, without defaults."""
    return _changed(normalize(o), HIST_KEYS)


def is_default(o):
    return not _changed(normalize(o), tuple(DEFAULTS))


def summary(o):
    """A short description for the Load list: 'Canyonlands, Ancient'."""
    o = normalize(o)
    t = dict((k, lab) for k, lab, _ in TERRAINS)[o["terrain"]]
    e = dict((k, lab) for k, lab, _ in ERAS)[o["era"]]
    return t if o["era"] == "mixed" else "%s, %s" % (t, e)


def label_of(table, key):
    for row in table:
        if row[0] == key:
            return row[1]
    return key


# ------------------------------------------------------------------------------------------------ the New World screen
def schema():
    """Everything the New World screen needs to draw the options: sections, labels, short descriptions, ranges."""
    def slider(key, label, desc, words, lo=-1.0, hi=1.0, step=0.25, advanced=True):
        # words: [at the minimum, below the default, the default, above it, at the maximum]
        return {"key": key, "type": "slider", "label": label, "desc": desc, "min": lo, "max": hi, "step": step,
                "default": DEFAULTS[key], "words": list(words), "advanced": advanced}
    return {
        "version": GEN_OPTIONS_VERSION,
        "sizes": SIZES,
        "sections": [
            {"id": "land", "title": "Land", "options": [
                {"key": "terrain", "type": "choice", "label": "Terrain", "default": DEFAULTS["terrain"],
                 "desc": "The shape of the world: how land and sea, mountains, rivers and ice are laid out.",
                 "choices": [{"value": k, "label": lab, "desc": desc} for k, lab, desc in TERRAINS]},
                slider("sea", "Sea", "How much of the world lies under the sea.",
                       ["Mostly land", "More land", "Normal", "More sea", "Mostly sea"]),
                slider("mountains", "Mountains", "How many mountain ranges, and how high they rise.",
                       ["Low and few", "Lower", "Normal", "Higher", "High and many"]),
                slider("rugged", "Ruggedness", "Rolling hills and cliffs, terraces and broken ground.",
                       ["Gentle", "Gentler", "Normal", "Rougher", "Rugged"]),
                slider("rivers", "Rivers", "How many rivers drain the land, and how broad they grow.",
                       ["Few", "Fewer", "Normal", "More", "Many"]),
                slider("climate", "Climate", "Shifts every climate colder or warmer: snow lines, deserts, jungles.",
                       ["Much colder", "Colder", "Normal", "Warmer", "Much warmer"]),
                slider("biome_scale", "Biome size", "How large each stretch of forest, desert or tundra is.",
                       ["Small", "Smaller", "Normal", "Larger", "Large"]),
            ]},
            {"id": "age", "title": "Age", "options": [
                {"key": "era", "type": "choice", "label": "Era", "default": DEFAULTS["era"],
                 "desc": "The age the world is set in: what its peoples know and build, their towns, stores and streets.",
                 "choices": [{"value": k, "label": lab, "desc": desc} for k, lab, desc in ERAS]},
            ]},
            {"id": "places", "title": "Settlements and sites", "options": [
                slider("density", "Settlements", "How close together the towns and villages lie.",
                       ["Sparse", "Sparser", "Normal", "Denser", "Dense"], advanced=False),
                {"key": "kinds", "type": "multi", "label": "Kinds of settlement", "default": DEFAULTS["kinds"], "advanced": True,
                 "desc": "Which kinds of place the peoples build (a kind left out becomes the nearest one allowed).",
                 "choices": [{"value": k, "label": lab} for k, lab in SETTLEMENT_KINDS]},
                slider("lost", "Sites of the lost age", "Vaults, temples, ziggurats and gates left by the precursor peoples.",
                       ["None", "Few", "Normal", "More", "Many"], lo=0.0, hi=2.0, step=0.25, advanced=False),
                {"key": "lost_kinds", "type": "multi", "label": "Kinds of lost-age site", "default": DEFAULTS["lost_kinds"],
                 "advanced": True, "desc": "Which kinds of ancient site stand in the wild.",
                 "choices": [{"value": k, "label": lab} for k, lab in LOST_KINDS]},
                slider("ruins", "Ruins", "Ruined towns, crumbling houses, crypts and watchtowers in the wild.",
                       ["Very few", "Fewer", "Normal", "More", "Many"], lo=0.0, hi=2.0, step=0.25),
                {"key": "hidden", "type": "bool", "label": "The hidden people", "default": True, "advanced": True,
                 "desc": "Heirs of the lost age living in remote valleys, off every map until someone finds them."},
            ]},
        ],
        "starts": [{"value": k, "label": lab} for k, lab in STARTS],
    }
