"""Culture-specific procedural naming for people, places, shops, events and books."""
from ..core.rng import rng_for

CULTURES = {
    "hearth": {
        "label": "Hearthfolk",
        "desc": "Agrarian river-valley folk of timber halls and thatched roofs, devout to the Hearthmother.",
        "female": ["Maela", "Rosalind", "Edda", "Wynn", "Tamsin", "Hilde", "Bryony", "Ottilie", "Marigold", "Elspeth", "Ada",
                   "Linnea", "Merryn", "Clover", "Isolde", "Gwen", "Hazel", "Elowen", "Brisa", "Nell", "Posy", "Willa"],
        "male": ["Edwin", "Tobin", "Aldric", "Bram", "Cedric", "Harlan", "Osric", "Rowan", "Wilmot", "Garrick", "Percival",
                 "Tam", "Corwin", "Benedict", "Hob", "Leofric", "Ambrose", "Fenwick", "Godric", "Jory", "Kit", "Oswin"],
        "sur_a": ["Ash", "Mill", "Thatch", "Green", "Barrow", "Hollow", "Bramble", "Under", "Holly", "Wheat", "Fen", "Brook",
                  "Stone", "Oak", "Marsh", "Hay", "Copper", "Wool", "Hearth", "Cold"],
        "sur_b": ["down", "ward", "er", "wood", "field", "ley", "well", "ridge", "wick", "ford", "hill", "bury", "brook",
                  "smith", "wright", "man", "hay", "kettle"],
        "place_a": ["Ash", "Mill", "Elder", "Green", "Thorn", "Honey", "Barley", "Wren", "Rook", "Fox", "Bramble", "Clover",
                    "Saint Edda's ", "Kettle", "Willow", "Hearth", "Dun", "Pen", "Har"],
        "place_b": ["ford", "brook", "stead", "wick", "ton", "bury", "dale", "mere", "field", "hollow", "cross", "well", "by", "ham"],
        "deity": "the Hearthmother",
        "values": {"faith": 0.7, "nature": 0.6, "wealth": 0.3, "martial": 0.3, "knowledge": 0.4, "industry": 0.3, "honor": 0.6, "freedom": 0.5},
    },
    "iron": {
        "label": "Ironclad Consortium",
        "desc": "Soot-stained guild cities ruled by boards of foundry magnates; brick, brass and steam.",
        "female": ["Greta", "Liesl", "Anneliese", "Ottilie", "Margarethe", "Ilse", "Hedda", "Klara", "Romy", "Frieda", "Sabine",
                   "Lotte", "Wilhelmina", "Edith", "Mina", "Henrike", "Agathe", "Vera"],
        "male": ["Heinrich", "Konrad", "Emil", "Gustav", "Lothar", "Anselm", "Bertold", "Ewald", "Kaspar", "Rudolf", "Otto",
                 "Wendel", "Ulrich", "Matthias", "Eckhart", "Fritz", "Viktor", "Albrecht"],
        "sur_a": ["Voss", "Kalt", "Eisen", "Kohl", "Stahl", "Rauch", "Kessel", "Brenn", "Hammer", "Funk", "Ruß", "Zahn", "Schmied",
                  "Gieß", "Dampf", "Nagel", "Ketten"],
        "sur_b": ["berg", "hoff", "mann", "stein", "werk", "hardt", "feld", "bach", "dorf", "kopf", "schmidt", "er"],
        "place_a": ["Kohl", "Eisen", "Rust", "Brenn", "Kessel", "Stahl", "Soot", "Gear", "Funken", "Hammer", "Iron", "Coke", "Ash"],
        "place_b": ["steig", "mark", "gate", "werk", "hafen", "burg", "forge", "stadt", "works", "heim", "furt", "shaft"],
        "deity": "the Great Engine",
        "values": {"faith": 0.2, "nature": 0.1, "wealth": 0.8, "martial": 0.4, "knowledge": 0.6, "industry": 0.95, "honor": 0.3, "freedom": 0.3},
    },
    "sun": {
        "label": "Sunvale Dominion",
        "desc": "Caravan princes of the dunes; sandstone domes, shaded courtyards and spice markets.",
        "female": ["Amaya", "Zahira", "Neyla", "Soraya", "Imara", "Laleh", "Talia", "Rahima", "Sefa", "Yasra", "Darya", "Noor",
                   "Ishani", "Mehri", "Ziva", "Anahita"],
        "male": ["Zahir", "Farrukh", "Kasim", "Darian", "Rashan", "Tarek", "Idris", "Malik", "Navid", "Omari", "Saif", "Bahram",
                 "Kaveh", "Ilyas", "Jamar", "Soren"],
        "sur_a": ["Al-", "Ben-", "Ibn ", "Dar ", "Sa", "Qa", "Mi", "Ha", "Za"],
        "sur_b": ["Qadir", "Rasheed", "Haddad", "Sahar", "Mirza", "Kassar", "Nadim", "Tahan", "Saffar", "Wahab", "Faris", "Amin"],
        "place_a": ["Qal'", "Sah", "Zar", "Dun", "Mir", "Ash", "Tal", "Kha", "Bah", "Is"],
        "place_b": ["ara", "imar", "esh", "abad", "ira", "qand", "sun", "dara", "oum", "akh"],
        "deity": "the Burning Eye",
        "values": {"faith": 0.6, "nature": 0.3, "wealth": 0.8, "martial": 0.5, "knowledge": 0.6, "industry": 0.4, "honor": 0.7, "freedom": 0.4},
    },
    "frost": {
        "label": "Frostholm Clans",
        "desc": "Hardy clans of the northern taiga; dark spruce longhouses and steep snow-shedding roofs.",
        "female": ["Sigrid", "Astrid", "Ingrid", "Solveig", "Thyra", "Ragna", "Hild", "Freydis", "Gudrun", "Liv", "Runa", "Eira",
                   "Ylva", "Svala", "Brynja"],
        "male": ["Bjorn", "Hakon", "Sigurd", "Ivar", "Torvald", "Leif", "Ragnar", "Ulf", "Eirik", "Halvar", "Knut", "Orm",
                 "Gunnar", "Vidar", "Arne"],
        "sur_a": ["Bjorn", "Hakon", "Sigurd", "Ivar", "Ulf", "Eirik", "Halvar", "Knut", "Orm", "Gunnar", "Frost", "Winter"],
        "sur_b": ["sson", "sdottir", "sen", "holm", "vik", "dahl"],
        "place_a": ["Kald", "Is", "Hrim", "Ulf", "Skog", "Fjell", "Rav", "Storm", "Grim", "Varg", "Snow"],
        "place_b": ["vik", "heim", "holm", "fjord", "stad", "gard", "nes", "by", "hall"],
        "deity": "the Winter Wolf",
        "values": {"faith": 0.5, "nature": 0.7, "wealth": 0.3, "martial": 0.85, "knowledge": 0.3, "industry": 0.3, "honor": 0.9, "freedom": 0.7},
    },
    "verdant": {
        "label": "Verdant Covenant",
        "desc": "Druidic stilt-village circles of the jungle and marsh, keepers of herbs and seed-lore.",
        "female": ["Ilani", "Moana", "Tavi", "Kaia", "Lumi", "Naru", "Siala", "Yarra", "Ometa", "Leilu", "Ama", "Ixchel", "Nalu"],
        "male": ["Tavo", "Kai", "Mako", "Ruan", "Teo", "Ilu", "Koru", "Nahu", "Pema", "Oren", "Tamu", "Rangi", "Akoni"],
        "sur_a": ["Fern", "Moss", "Rain", "Vine", "Root", "Leaf", "Reed", "Bloom", "Mist", "Orchid"],
        "sur_b": ["walker", "song", "keeper", "weaver", "heart", "shade", "runner", "caller"],
        "place_a": ["Ilu", "Tava", "Moa", "Kai", "Naru", "Lum", "Ome", "Yar", "Siu"],
        "place_b": ["mara", "tuku", "ana", "lani", "rua", "pai", "wenu", "tora"],
        "deity": "the Green Mother",
        "values": {"faith": 0.7, "nature": 0.95, "wealth": 0.2, "martial": 0.3, "knowledge": 0.6, "industry": 0.1, "honor": 0.5, "freedom": 0.7},
    },
    "aurelian": {
        "label": "Aurelian Crown",
        "desc": "A gilded aristocracy of marble colonnades, barons, courtiers and endless intrigue.",
        "female": ["Livia", "Aurelia", "Octavia", "Cassia", "Valeria", "Seraphine", "Lucilla", "Junia", "Flavia", "Severina",
                   "Calla", "Marcella", "Drusilla", "Antonia", "Vesta"],
        "male": ["Cassian", "Aurelius", "Lucan", "Severin", "Maximus", "Darius", "Marius", "Octavian", "Julian", "Florian",
                 "Tiberius", "Valerian", "Corvin", "Adrian", "Silvan"],
        "sur_a": ["Var", "Sept", "Aur", "Corv", "Lucr", "Valer", "Dom", "Ser", "Fabr", "Claud", "Mont"],
        "sur_b": ["ro", "imus", "elian", "inus", "etius", "ian", "aris", "onius", "ellan"],
        "place_a": ["Aur", "Vell", "Cael", "Sol", "Aqu", "Lumen", "Cor", "Serap", "Ven", "Alb"],
        "place_b": ["aris", "um", "entia", "ona", "ium", "ora", "acia", "is", "ano"],
        "deity": "the Radiant Throne",
        "values": {"faith": 0.5, "nature": 0.3, "wealth": 0.85, "martial": 0.5, "knowledge": 0.6, "industry": 0.4, "honor": 0.7, "freedom": 0.2},
    },
    "meridian": {
        "label": "Neo-Meridian Republic",
        "desc": "Glass-and-concrete metropolises of banks, boardrooms, traffic lights and neon after dark.",
        "female": ["Ava", "Jordan", "Priya", "Maya", "Chloe", "Nadia", "Elena", "Harper", "Zoe", "Sofia", "Taylor", "Morgan",
                   "Riley", "Camila", "Leah", "Imani", "Grace", "Hana", "Vanessa", "Simone", "Brooke", "Dana"],
        "male": ["Marcus", "Ethan", "Julian", "Daniel", "Andre", "Kenji", "Lucas", "Noah", "Omar", "Ryan", "Miles", "Jason",
                 "Victor", "Malcolm", "Derek", "Theo", "Adrian", "Carter", "Elliot", "Sam", "Nate", "Gabriel"],
        "sur_a": [],
        "sur_b": ["Hale", "Chen", "Reed", "Natarajan", "Okafor", "Vasquez", "Sterling", "Park", "Whitmore", "Blake", "Kowalski",
                  "Moreau", "Bishop", "Lindqvist", "Ramos", "Fischer", "Achebe", "Novak", "Tanaka", "Grant", "Delacroix",
                  "Ashworth", "Mercer", "Quinn", "Holloway", "Sato", "Banerjee", "Lowell", "Cross", "Vance"],
        "place_a": ["New ", "Port ", "", "", "East ", "North ", "Upper "],
        "place_b": ["Meridian", "Halcyon", "Brightwater", "Ashby Heights", "Kingsbridge", "Silverlake", "Harborview",
                    "Redmont", "Glasshaven", "Novaport", "Westgate", "Crown Point", "Sterling City", "Lumen Bay"],
        "deity": "the Market",
        "values": {"faith": 0.15, "nature": 0.2, "wealth": 0.95, "martial": 0.3, "knowledge": 0.8, "industry": 0.8, "honor": 0.3, "freedom": 0.8},
    },
    "ashen": {
        "label": "Ashen Remnant",
        "desc": "Scavenger warbands of the blighted ashlands, living in rust shanties around dead machines.",
        "female": ["Vex", "Sable", "Rook", "Cinder", "Nyx", "Scar", "Wren", "Jinx", "Hex", "Ember", "Grit", "Shade"],
        "male": ["Krag", "Rusk", "Gore", "Slate", "Bolt", "Ash", "Tusk", "Rivet", "Crank", "Vile", "Snag", "Dregs"],
        "sur_a": ["Rust", "Ash", "Bone", "Scrap", "Cinder", "Grim", "Black", "Rot", "Iron", "Smog"],
        "sur_b": ["jaw", "eye", "hand", "tooth", "gut", "skull", "maw", "heart", "spine"],
        "place_a": ["Cinder", "Rotgut ", "Rust", "Scrap", "Blight", "Smog", "Ash", "Gallows ", "Bone"],
        "place_b": ["pit", "Hollow", "yard", "heap", "maw", "den", "warren", "spike", "ditch"],
        "deity": "the Dead Machine",
        "values": {"faith": 0.4, "nature": 0.1, "wealth": 0.6, "martial": 0.9, "knowledge": 0.2, "industry": 0.5, "honor": 0.1, "freedom": 0.9},
    },
    "stone": {
        "label": "Stonewright Guilds",
        "desc": "Mountain miner-guilds carving terraced towns of granite and deepslate into the peaks.",
        "female": ["Mira", "Teodora", "Vesna", "Jelena", "Dragana", "Ludmila", "Zora", "Milena", "Bojana", "Radka", "Snezana"],
        "male": ["Dragan", "Vlad", "Bogdan", "Radomir", "Stanko", "Milos", "Zoran", "Branimir", "Dusan", "Ognjen", "Petar"],
        "sur_a": ["Kamen", "Gor", "Rud", "Zlat", "Kov", "Stan", "Medv", "Kras", "Gran"],
        "sur_b": ["ovic", "ski", "ar", "enko", "ich", "ov"],
        "place_a": ["Kamen", "Deep", "Gor", "Rud", "Zlat", "Granite ", "High", "Iron"],
        "place_b": ["ograd", "holt", "nik", "ovo", "ica", "Delve", "spire", "drift"],
        "deity": "the Deep Father",
        "values": {"faith": 0.5, "nature": 0.3, "wealth": 0.6, "martial": 0.5, "knowledge": 0.5, "industry": 0.8, "honor": 0.8, "freedom": 0.4},
    },
    # ---- generation 2 -------------------------------------------------------------------------------------
    "neo": {
        "label": "Neon Prefectures",
        "desc": "Dense lantern-lit towns of narrow lanes, shrines and pagodas among glass towers; noodle bars, arcades and tea "
                "houses that never close, and cherry blossom along the canals.",
        "female": ["Aiko", "Yumi", "Sakura", "Mei", "Hana", "Rin", "Sora", "Nanami", "Kaede", "Emi", "Haruka", "Mio", "Akari",
                   "Chihiro", "Natsuki", "Yuna", "Asuka", "Kiyomi", "Misaki", "Hotaru"],
        "male": ["Haruki", "Kenta", "Ren", "Daichi", "Sho", "Takumi", "Kaito", "Riku", "Hiroshi", "Yuto", "Isamu", "Jiro",
                 "Kazuki", "Makoto", "Noboru", "Shin", "Tatsuya", "Akira", "Kenji", "Ryo"],
        "sur_a": [],
        "sur_b": ["Takeda", "Mori", "Hoshino", "Aoki", "Fujikawa", "Kurosawa", "Ishida", "Nakamura", "Shimizu", "Tsukino",
                  "Hayashi", "Kaneda", "Sakamoto", "Yoshida", "Arakawa", "Minami", "Ozawa", "Kitano", "Sugimoto", "Wada"],
        "place_a": ["Hoshi", "Kuro", "Aka", "Shiro", "Kawa", "Yama", "Tsuki", "Kaze", "Hana", "Mizu", "Sakura", "Kiri", "Neo "],
        "place_b": ["machi", "gawa", "zaka", "dera", "shima", "hara", "mura", "bashi", "oka", "no", "juku", "kawa"],
        "deity": "the Thousand Lanterns",
        "values": {"faith": 0.45, "nature": 0.55, "wealth": 0.7, "martial": 0.35, "knowledge": 0.75, "industry": 0.8, "honor": 0.75, "freedom": 0.55},
    },
    "elder": {
        "label": "Elder Remnant",
        "desc": "Keepers of the lost age, living hidden in mountain-ringed valleys among halls of jade and gold lit by rune lamps; "
                "few outsiders have ever found them, and fewer were let go.",
        "female": ["Aethra", "Myrrin", "Oshael", "Velis", "Zharra", "Ninaru", "Ithriel", "Selune", "Caedra", "Ysolde", "Amaru",
                   "Lirael", "Tessaly", "Orwen"],
        "male": ["Ilsevar", "Tesh", "Ulvane", "Quellan", "Aurek", "Dovran", "Kethris", "Morvain", "Sarith", "Thalen", "Vaelor",
                 "Orrin", "Halvex", "Ebrim"],
        "sur_a": ["Vael", "Ith", "Aur", "Oth", "Sel", "Myr", "Zan", "Quel", "Ras", "Thal"],
        "sur_b": ["andir", "orath", "esh", "ion", "ael", "imar", "oneth", "uvar", "eris"],
        "place_a": ["Ith", "Vael", "Aur", "Oth", "Myr", "Zan", "Sel", "Quel", "Thal", "Ras", "Esh"],
        "place_m": ["", "", "", "al", "e", "or", "un", "ae"],
        "place_b": ["aranth", "ion", "oreth", "imar", "uvel", "andis", "eshar", "ovan", "irith"],
        "deity": "the Sleeping Core",
        "values": {"faith": 0.75, "nature": 0.6, "wealth": 0.5, "martial": 0.4, "knowledge": 0.9, "industry": 0.3, "honor": 0.8, "freedom": 0.4},
    },
}

CULTURE_KEYS = list(CULTURES.keys())


def given_name(rng, culture, sex):
    c = CULTURES[culture]
    pool = c["female"] if sex == "F" else c["male"]
    name = rng.choice(pool)
    if rng.random() < 0.18 and culture not in ("meridian", "neo"):
        # occasional syllable variation keeps names from repeating too often
        name = name[:max(2, len(name) - rng.randint(1, 2))] + rng.choice(["a", "e", "in", "ia", "o", "en", "ra", "an", "is"])
    return name


def surname(rng, culture):
    c = CULTURES[culture]
    if not c["sur_a"]:
        return rng.choice(c["sur_b"])
    if culture == "frost":
        return rng.choice(c["sur_a"]) + rng.choice(["sson", "sdottir", "sen", "holm", "vik"])
    return rng.choice(c["sur_a"]) + rng.choice(c["sur_b"])


def place_name(rng, culture):
    c = CULTURES[culture]
    a = rng.choice(c["place_a"])
    if c.get("place_m"):
        a = a + rng.choice(c["place_m"])          # an older tongue: roots, a joining syllable, an ending
    b = rng.choice(c["place_b"])
    name = (a + b).strip()
    if culture == "meridian":
        name = (a + b).strip()
    if culture == "neo" and a.endswith(" "):
        name = a + b[0].upper() + b[1:]            # "Neo Bashi", not "Neo bashi"
    return name[0].upper() + name[1:]


# -- names that come out of a place's own story (used by the version-2 chronicle, which names every place) ----
def _suffixes(c):
    return [x for x in c["place_b"] if x[:1].islower()]


def person_root(culture, person):
    """The part of a founder's name a place would be named after ('Vossberg' -> 'Voss', 'Al-Qadir' -> 'Qadir')."""
    c = CULTURES.get(culture)
    if not c or not person:
        return None
    last = person.get("last") or ""
    if culture == "frost":
        return person.get("first") or None        # the northern clans name a steading for the one who raised it
    if not c["sur_a"]:
        return last or None
    if culture == "sun":
        for a in sorted(c["sur_a"], key=len, reverse=True):
            if last.startswith(a) and len(last) > len(a):
                return last[len(a):]
        return last or None
    for a in sorted(c["sur_a"], key=len, reverse=True):
        if last.startswith(a):
            return a
    return last or None


def founder_place(rng, culture, person):
    """A settlement named for its founder, in the founder's own tongue ('Bjornvik', 'Qadirabad', 'Port Holloway')."""
    c = CULTURES.get(culture)
    root = person_root(culture, person)
    if not c or not root:
        return None
    if culture == "meridian":
        name = (rng.choice(c["place_a"]) + root).strip()
    else:
        sufs = _suffixes(c)
        if not sufs:
            return None
        name = root + rng.choice(sufs)
    return name[0].upper() + name[1:]


def place_root(culture, name):
    """The lexicon root a place name was built on ('Thornford' -> 'Thorn', 'North Halcyon' -> 'Halcyon')."""
    c = CULTURES.get(culture)
    if not c or not name:
        return None
    if culture == "meridian":
        for b in sorted(c["place_b"], key=len, reverse=True):
            if name.endswith(b):
                return b
        return None
    for a in sorted((x for x in c["place_a"] if x.strip() and not x.endswith(" ")), key=len, reverse=True):
        if name.startswith(a) and len(name) > len(a):
            return a
    return None


def sister_place(rng, culture, mother_name):
    """A daughter settlement sharing the root of the town its settlers came from ('Thornford' -> 'Thornwick')."""
    c = CULTURES.get(culture)
    root = place_root(culture, mother_name)
    if not c or not root:
        return None
    if culture == "meridian":
        pre = [x for x in c["place_a"] if x.strip()]
        return rng.choice(pre) + root if pre else None
    sufs = _suffixes(c)
    if not sufs:
        return None
    mid = rng.choice(c["place_m"]) if c.get("place_m") else ""
    return root + mid + rng.choice(sufs)


SHOP_ADJ = ["Gilded", "Rusty", "Crooked", "Merry", "Silent", "Brass", "Velvet", "Iron", "Golden", "Copper", "Wandering",
            "Laughing", "Sleeping", "Black", "Red", "Honest", "Lucky", "Weary", "Clockwork", "Smoky", "Hidden", "Grand",
            "Humble", "Painted", "Broken", "Little", "Old", "Last"]
SHOP_NOUN = {
    "Bakery": ["Loaf", "Crust", "Oven", "Bun", "Hearth", "Flour Sack", "Rolling Pin"],
    "Tavern": ["Anchor", "Boar", "Tankard", "Gear", "Goose", "Lantern", "Kettle", "Raven", "Stag", "Flagon", "Cog"],
    "Smithy": ["Anvil", "Hammer", "Tongs", "Bellows", "Forge"],
    "Pawnshop": ["Pawn", "Bargain", "Second Chance", "Lost & Found", "Ledger"],
    "Clothier": ["Thread", "Needle", "Button", "Bobbin", "Thimble"],
    "Boutique": ["Silk", "Ribbon", "Mirror", "Velvet", "Lace"],
    "Butchery": ["Cleaver", "Hook", "Chop", "Shank"],
    "Apothecary": ["Mortar", "Phial", "Herb", "Remedy", "Leech"],
    "General Store": ["Barrel", "Sack", "Crate", "Scale", "Shelf"],
}


def shop_name(rng, store_type, owner_last, culture):
    if culture == "neo":
        mod = {"Tavern": "Izakaya", "Eatery": "Diner", "Bakery": "Bakery", "General Store": "Mart", "Coffee Shop": "Kissaten",
               "Noodle Bar": "Noodle Bar", "Arcade": "Arcade", "Convenience Store": "Konbini"}.get(store_type, store_type)
        style = rng.random()
        if style < 0.4:
            return f"{owner_last} {mod}"
        if style < 0.75:
            return f"{rng.choice(['Lantern', 'Neon', 'Moon', 'Sakura', 'Kitsune', 'Starlight', 'Crane', 'Tsuki', 'Koi'])} {mod}"
        return f"{mod} {rng.choice(['Hoshi', 'Akari', 'Kaze', 'Hana', 'Yume', 'Mirai'])}"
    if culture == "elder":
        return f"{rng.choice(['House of', 'Hall of', 'Vault of'])} {owner_last}"
    if culture == "meridian":
        mod = {"Bakery": "Bakehouse", "Tavern": "Bar & Grill", "Bank": "Financial", "Pawnshop": "Pawn & Loan",
               "General Store": "Market", "Boutique": "Boutique", "Clinic": "Medical Center", "Eatery": "Diner",
               "Exchange": "Exchange", "Bank HQ": "Bancorp"}.get(store_type, store_type)
        style = rng.random()
        if style < 0.4:
            return f"{owner_last}'s {mod}"
        if style < 0.7:
            return f"{rng.choice(['Metro', 'Urban', 'Prime', 'Nova', 'Summit', 'Harbor', 'Liberty', 'Apex'])} {mod}"
        return f"{owner_last} & Co. {mod}"
    nouns = SHOP_NOUN.get(store_type)
    r = rng.random()
    if nouns and r < 0.55:
        return f"The {rng.choice(SHOP_ADJ)} {rng.choice(nouns)}"
    if r < 0.8:
        return f"{owner_last}'s {store_type}"
    return f"{store_type} of {owner_last}"


WAR_WORDS = ["Ashen", "Broken Crown", "Iron Tide", "Red Harvest", "Seven Bells", "Burning Gears", "Silent Bridge", "Black Rain",
             "Shattered Oath", "Cinder", "Salt", "Long Winter", "Copper", "Grey Banners", "Hollow Sun", "Rusted Chains"]
PLAGUES = ["Grey Cough", "Rust Lung", "Weeping Pox", "Marsh Fever", "Sweating Sickness", "Black Bile", "Gear Rot", "Pale Ague"]
INVENTIONS = [
    ("the windmill", "windmill"), ("the waterwheel", "waterwheel"), ("the printing press", "printing"), ("gunpowder", "gunpowder"),
    ("the steam boiler", "steam"), ("the blast furnace", "steel"), ("clockwork automatons", "automaton"), ("the telegraph", "telegraph"),
    ("electric light", "electric"), ("the lens", "optics"), ("vaccination", "medicine"), ("double-entry bookkeeping", "banking"),
    ("the joint-stock company", "stocks"), ("reinforced concrete", "concrete"), ("the rifled barrel", "rifles"),
    ("paper money", "banknotes"), ("the analytical engine", "computing"), ("glassblowing", "glass"), ("crop rotation", "agriculture"),
]

BOOK_TOPICS = ["history", "farming", "romance", "poetry", "medicine", "alchemy", "law", "theology", "engineering", "travel",
               "bestiary", "cooking", "economics", "genealogy", "folklore"]


def book_title(rng, topic, culture, subject=None):
    c = CULTURES[culture]
    t = {
        "history": [f"A Chronicle of {subject or 'the Old Wars'}", f"The Fall of {subject or 'Kings'}", "Ashes and Ledgers",
                    f"The {rng.choice(WAR_WORDS)} Years"],
        "farming": ["On the Turning of Soil", "Seeds and Seasons", "The Patient Furrow", "Of Bees and Barley"],
        "romance": ["Letters Never Sent", "The Clockmaker's Daughter", "A Heart of Brass", "Under the Willow Moon"],
        "poetry": ["Smoke Over Water", "Verses of the Hearth", "Rust Sonnets", "Small Lights"],
        "medicine": ["On Blood and Its Courses", "The Surgeon's Hand", "Fevers and Their Cures", "Anatomy of the Living"],
        "alchemy": ["The Seven Tinctures", "On Volatile Salts", "Distillations", "The Green Lion"],
        "law": ["Codex of the Realm", "On Property and Theft", "The Debtor's Rights"],
        "theology": [f"Hymns to {c['deity']}", f"The Will of {c['deity']}", "Meditations on the Last Flame"],
        "engineering": ["Principles of the Gear", "Steam and Its Uses", "On Load-Bearing Arches", "The Pump and the Valve"],
        "travel": [f"Roads to {subject or 'the South'}", "A Wanderer's Ledger", "Beyond the Ash Line"],
        "bestiary": ["Things That Walk at Night", "Beasts of the Deep Places", "The Wolf and the Flock"],
        "cooking": ["The Generous Table", "Mushroom Wine and Other Delights", "Bread for a Hungry Town"],
        "economics": ["The Invisible Ledger", "On Prices", "Debt: A Short History", "Shares and Shadows"],
        "genealogy": [f"The House of {subject or 'Varro'}", "Branches and Roots"],
        "folklore": ["Tales the Grandmothers Tell", "The Ghost of the Mill", "Why the Moon Rusts"],
    }
    return rng.choice(t.get(topic, ["Untitled"]))


def nickname(rng, tags):
    pool = []
    if "brave" in tags:
        pool += ["the Bold", "Ironheart"]
    if "greedy" in tags:
        pool += ["Coinpurse", "the Grasping"]
    if "kind" in tags:
        pool += ["the Gentle", "Sweetbread"]
    if "violent" in tags:
        pool += ["Knuckles", "the Butcher"]
    if "musician" in tags:
        pool += ["Fiddles", "Songbird"]
    if "lazy" in tags:
        pool += ["Sleepy", "Slowpoke"]
    if not pool:
        return None
    return rng.choice(pool)


def demo():
    r = rng_for("demo")
    for c in CULTURE_KEYS:
        print(c, given_name(r, c, "F"), given_name(r, c, "M"), surname(r, c), place_name(r, c),
              shop_name(r, "Tavern", surname(r, c), c))


if __name__ == "__main__":
    demo()
