"""Clothes of the generation-2 peoples: the Neon Prefectures ("neo") and the Elder Remnant ("elder").

Headless (no browser): generates outfits straight from the clothing engine and the NPC generator, then runs a world,
and checks that

  * every new garment is well formed: a real slot, sex, wealth range, warmth, formality and palette, body coverage
    that fits its cut (a yukata covers chest, belly, back, pelvis, buttocks and thighs), kits and uniforms that
    make sense - and a shape the browser can paint (the kinds, styles and options are looked up in web/js/skin.js);
  * neo and elder people of either sex, every wealth tier (0-4), every age (child, teen, adult, old) and every
    season always get a complete outfit - every base slot filled, or a one-piece robe or dress in place of the
    trousers - that covers what a public place expects covered, and is warm enough in winter;
  * everything they wear fits their people: a garment made for another people never, the Elder Remnant only their
    own clothes and a few timeless basics; the rules of the kits hold (zori and tabi only with wafuku, nothing but
    wafuku with a kimono), uniforms only at work for their trade, school clothes only for the young;
  * every profession either people can have (every station, workplace and fallback job) gives a complete work
    outfit, and the trades with clothes of their own are recognisable by them;
  * the outfits have the character of the people: the Prefectures mostly in street fashion with yukata in summer
    and kimono for the wealthy, the Remnant in robes and long tunics;
  * nightwear, newborns, shop stock, and records from older saves (dressed again once, deterministically, and
    only when they wear their own clothes) are right, and survive a save;
  * dressing (the real NPC manager): newborns of every people are dressed decently in their own people's baby clothes
    and grow into a child's wardrobe at two (older saves' babies and toddlers too); no garment is ever lost or doubled
    by changing, dressing at home or away, lending (to people or the player), full pockets or tidying up (a long random
    walk through all of it); lent, found or carried clothes go on only if right for the wearer's sex and age; everyone
    changes into nightwear for bed and out of it in the morning (naps by day in day clothes); every change of clothes
    is sent to the browser; winter layers keep the kit rules; wardrobe chests hold their town's people's clothes;
  * in the live simulation (a world with a Prefectures town and a Remnant valley) the people woken around the
    player wear nothing but their own people's clothes through an evening, a night and a morning, change for bed
    and work, and are dressed exactly the same after a save and a reload; then a night with the clock running forward:
    everyone in bed in nightwear, everyone up dressed by mid-morning, every change of clothes sent, nothing doubled
    (skip this part with "quick");
  * the older peoples are unchanged: they never wear a neo or elder garment, and their outfits are exactly what
    they were before the generation-2 clothes were added (a fingerprint of thousands of seeded outfits,
    tests/golden_clothes.json; re-record with "record" only when their clothes are changed on purpose).

    python3 tests/test_culture_clothing.py           (check, about 2-3 minutes)
    python3 tests/test_culture_clothing.py quick     (without the live simulation, about 15 s)
    python3 tests/test_culture_clothing.py record    (rewrite the older peoples' fingerprint)
"""
import collections
import copy
import hashlib
import json
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
GOLDEN = os.path.join(HERE, "golden_clothes.json")

from sentient.items import clothing as C  # noqa: E402

OLD_CULTURES = ["hearth", "iron", "sun", "frost", "verdant", "aurelian", "meridian", "ashen", "stone"]
NEW_CULTURES = ["neo", "elder"]
SEASONS = ["spring", "summer", "autumn", "winter"]
# every trade a person can have: profession stations, generic workplaces, the fallback jobs and the specials
PROFESSIONS = ["butcher", "baker", "blacksmith", "carpenter", "weaver", "tailor", "tanner", "potter", "glassblower", "brewer",
               "alchemist", "jeweler", "printer", "scribe", "cheesemaker", "chandler", "beekeeper", "dyer", "miller", "mason",
               "gunsmith", "tinkerer", "fishmonger", "grocer", "barkeep", "cook", "pawnbroker", "banker", "stockbroker", "doctor",
               "priest", "librarian", "merchant", "clothier", "barber", "animal_trainer", "armorer", "fletcher", "farmer",
               "lumberjack", "miner", "guard", "noble", "musician", "teacher", "florist", "executive", "builder", "fisher",
               "hunter", "shepherd", "clerk", "soldier", "laborer", "barista", "explorer", "noodle_chef", "arcade_keeper",
               "curator", "cashier"]
# persona-like tags for the fingerprint (fixed here, so the fingerprint depends on the clothing engine alone)
FP_TAGS = ["casual", "modern", "sporty", "preppy", "trendy", "rustic", "practical", "outdoorsy", "traditional", "elegant",
           "aristocratic", "formal", "professional", "neat", "flashy", "flirtatious", "romantic", "modest", "quaint", "cozy",
           "rebellious", "punk", "menacing", "rough", "destitute", "spiritual", "bohemian", "natural", "intellectual", "bookish",
           "cool", "secretive", "cheerful", "rugged", "disciplined", "lawful", "martial", "humble", "regal", "comfortable", "shy",
           "gentle", "kind", "outgoing", "playful", "funny", "refined", "creative", "hardworking", "elderly", "working",
           "proud", "impulsive", "plain", "clean"]
# trades whose work clothes in each people include a garment made for that trade, and which (any one of these)
TRADE_LOOK = {
    "neo": {"priest": {"shrine_vestments", "miko_vestments"}, "noodle_chef": {"samue_top"}, "barista": {"cafe_shirt"},
            "cashier": {"store_uniform"}, "arcade_keeper": {"arcade_shirt"}, "farmer": {"noragi"}, "builder": {"tobi_shirt"},
            "guard": {"patrol_jacket", "patrol_cap", "uniform_shirt"}, "stockbroker": {"office_shirt"}, "fishmonger": {"kappogi"},
            "blacksmith": {"samue_top"}, "explorer": {"utility_vest", "plaid_shirt"}},
    "elder": {"priest": {"keeper_vestments"}, "guard": {"warden_scale_coat"}, "soldier": {"warden_scale_coat"},
              "scribe": {"lorekeeper_robe"}, "librarian": {"lorekeeper_robe"}, "doctor": {"healer_robe"}, "merchant": {"steward_robe"},
              "cook": {"hearthkeeper_tunic"}, "blacksmith": {"artisan_smock"}, "miner": {"delver_jerkin"}, "farmer": {"terrace_smock"},
              "explorer": {"pathfinder_tunic"}, "noodle_chef": {"hearthkeeper_tunic"}, "curator": {"lorekeeper_robe"}},
}
FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# ------------------------------------------------------------------ the older peoples' fingerprint
def fp_tags(rng):
    tags = {}
    for tg in FP_TAGS:
        if rng.random() < 0.4:
            tags[tg] = round(rng.random(), 3)
    if rng.random() < 0.08:
        tags["_myopia"] = 1.0
    return tags


def canon(outfit):
    return sorted([slot, g["k"], g["col"], g["col2"], g["pat"], g["q"], g["seed"]] for slot, g in (outfit or {}).items())


def fingerprint(culture, n=400):
    """Seeded outfits, wardrobes, nightwear and shop picks of one people, hashed."""
    rng = random.Random("clothes-of-" + culture)
    rec = []
    for _ in range(n):
        sex = rng.choice("mf")
        age = rng.choice([4, 9, 12, 15, 17, 24, 38, 55, 72])
        wt = rng.randint(0, 4)
        occ = rng.choice(PROFESSIONS + [None, None])
        season = rng.choice(SEASONS)
        work = rng.random() < 0.5
        tags = fp_tags(rng)
        rec.append(canon(C.make_outfit(rng, sex, tags, occ, culture, wt, season, work, age=age)))
    for _ in range(n // 4):
        sex, age, wt = rng.choice("mf"), rng.choice([6, 16, 30, 66]), rng.randint(0, 4)
        wd = C.wardrobe_for(rng, sex, fp_tags(rng), rng.choice(PROFESSIONS), culture, wt, age=age)
        rec.append([canon(wd["work"]), canon(wd["casual"]), canon({str(i): g for i, g in enumerate(wd["extra"])}), canon(wd["sleep"])])
    for _ in range(n // 4):
        rec.append(canon(C.nightwear_set(rng, rng.choice("mf"), rng.choice([7, 30]), rng.randint(0, 4))))
    for _ in range(n // 2):
        slot = rng.choice(C.SLOTS)
        rec.append([slot, C.pick(slot, rng, rng.choice("mf"), fp_tags(rng), None, culture, rng.randint(0, 4), rng.choice(SEASONS))])
    return hashlib.sha1(json.dumps(rec, sort_keys=True).encode("utf-8")).hexdigest()


def record():
    out = {c: fingerprint(c) for c in OLD_CULTURES}
    with open(GOLDEN, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
        f.write("\n")
    print("recorded", GOLDEN, "for", ", ".join(OLD_CULTURES))
    return 0


# ------------------------------------------------------------------ helpers
def key_of(g):
    return g["k"].split(":", 1)[1]


def tmpl(g):
    return C.CLOTHES[key_of(g)]


def one_piece(o):
    top = o.get("outer_top")
    return bool(top) and tmpl(top)["shape"].get("kind") in ("dress", "robe")


def complete(o, sex):
    """Underwear, a top, trousers or a skirt (or a one-piece robe or dress), socks and shoes - and a woman or girl
    has something under her top."""
    need = ["inner_bottom", "outer_top", "feet_inner", "feet_outer"] + (["inner_top"] if sex == "f" else [])
    missing = [s for s in need if s not in o]
    if not one_piece(o) and "outer_bottom" not in o:
        missing.append("outer_bottom")
    return missing


def problems(o, culture, sex, age, work, occ):
    """Everything wrong with one outfit for one person, as a list of words (empty when right)."""
    bad = ["missing " + s for s in complete(o, sex)]
    if C.modesty_state(o) > 0.1:
        bad.append("too bare (%.2f)" % C.modesty_state(o))
    kits = [tmpl(g).get("kit") for g in o.values() if tmpl(g).get("kit")]
    sole = [tmpl(g)["kit"] for g in o.values() if tmpl(g).get("sole")]
    for slot, g in o.items():
        k, t = key_of(g), tmpl(g)
        if t["slot"] != slot:
            bad.append("%s in the %s slot" % (k, slot))
        if not C.fits_culture(k, t, culture):
            bad.append("%s is not %s dress" % (k, culture))
        if culture == "elder" and "elder" not in (t["cult"] or ()) and k not in C.CULTURE_DRESS["elder"]["basics"]:
            bad.append("%s is not of the Remnant" % k)
        if t["g"] not in ("u", sex):
            bad.append("%s is for the other sex" % k)
        if not C.age_ok(k, age):
            bad.append("%s at %d" % (k, age))
        if t.get("needs") and t["needs"] not in kits:
            bad.append("%s without %s" % (k, t["needs"]))
        if sole and slot in C.SOLE_SLOTS and t.get("kit") != sole[0]:
            bad.append("%s worn with a %s robe" % (k, sole[0]))
        if t.get("uniform") and not (work and occ in t["occ"]):
            bad.append("%s off duty" % k)
        if t.get("ctx"):
            bad.append("%s (%s wear) in the day" % (k, t["ctx"]))
    return bad


def people(culture, n, seed):
    """Persona tags of n people of a people, from the real NPC generator."""
    from sentient.life.npc import make_npc
    rng = random.Random(seed)
    out = []
    for i in range(n):
        d = make_npc(rng, "p%d" % i, None, None, culture=culture, age=rng.choice([8, 15, 25, 40, 60]), wealth_tier=rng.randint(0, 4))
        out.append((d["sex"], d["tags"]))
    return out


# ------------------------------------------------------------------ the checks
def check_catalogue():
    # the words the skin painter knows: quoted names, option reads (s.obi), keys of its lookup tables (hip: 10)
    skin = open(os.path.join(ROOT, "web", "js", "skin.js"), encoding="utf-8").read()
    known = set(re.findall(r"'([a-z_]+)'", skin)) | set(re.findall(r"\b(?:s|o)\.([a-z_]+)\b", skin)) | \
        set(re.findall(r"[{,]\s*([a-z_]+)\s*:", skin))
    # ... and what its default paths draw: tees and shirts, any socks, trousers, shoes, a plain jacket of any cut
    known |= {"tee", "shirt", "socks", "pants", "shoes", "boxers", "blazer", "suit", "utility"}
    new = {k: t for k, t in C.CLOTHES.items() if t["cult"] and set(t["cult"]) <= set(NEW_CULTURES)}
    neo_only = [k for k, t in new.items() if tuple(t["cult"]) == ("neo",)]
    elder_only = [k for k, t in new.items() if tuple(t["cult"]) == ("elder",)]
    check(len(neo_only) >= 40 and len(elder_only) >= 35, "a wardrobe of their own: %d neo garments, %d elder garments"
          % (len(neo_only), len(elder_only)))
    shared = [k for k, t in C.CLOTHES.items() if t["cult"] and "neo" in t["cult"] and len(t["cult"]) > 1]
    check(len(shared) >= 25, "neo variants of fitting older garments (%d, e.g. jeans, sneakers, hoodies, wool coats)" % len(shared))
    bad = []
    kits = {t.get("kit") for t in C.CLOTHES.values() if t.get("kit")}
    for k, t in new.items():
        lo, hi = t["wealth"]
        if t["slot"] not in C.SLOTS or t["g"] not in ("m", "f", "u") or not (0 <= lo <= hi <= 4):
            bad.append(k + ": slot/sex/wealth")
        if not (0.0 <= t["warmth"] <= 1.2 and 0.0 <= t["formal"] <= 1.0) or len(t["tags"]) < 2 or t["pal"] not in C.PALETTES:
            bad.append(k + ": warmth/formality/tags/palette")
        if not set(t["cover"]) <= set(C.REGIONS):
            bad.append(k + ": unknown body regions")
        sh = t["shape"]
        if t["slot"] in ("outer_top", "outer_bottom", "inner_bottom", "feet_outer", "feet_inner") and not t["cover"]:
            bad.append(k + ": covers nothing")
        if sh.get("kind") in ("robe", "dress") and t["slot"] == "outer_top" and sh.get("length") in ("ankle", "floor"):
            want = {"chest", "abdomen", "back", "pelvis", "buttocks", "thighs", "shins"} | (
                {"upper_arms", "forearms"} if sh.get("sleeve") in ("long", "wide") else set())
            if not want <= set(t["cover"]):
                bad.append(k + ": a long robe must cover " + ", ".join(sorted(want - set(t["cover"]))))
        if t["slot"] == "outer_bottom" and sh.get("length") in ("full", "ankle") and not {"pelvis", "buttocks", "thighs", "shins"} <= set(t["cover"]):
            bad.append(k + ": full-length trousers or skirt must cover the legs")
        if t["slot"] == "inner_bottom" and not {"pelvis", "buttocks"} <= set(t["cover"]):
            bad.append(k + ": underwear must cover pelvis and buttocks")
        if t["slot"] == "outer_top" and sh.get("kind") not in ("vest", "harness") and not {"chest", "abdomen", "back"} <= set(t["cover"]):
            bad.append(k + ": a top must cover chest, belly and back")
        if t.get("needs") and t["needs"] not in kits:
            bad.append(k + ": needs a kit nobody makes")
        if (t.get("sole") and not t.get("kit")) or (t.get("uniform") and not t["occ"]):
            bad.append(k + ": sole without a kit, or a uniform for no trade")
        if t.get("season") and t["season"] not in SEASONS:
            bad.append(k + ": unknown season")
        # the browser must know how to paint it
        kind = sh.get("kind")
        if kind not in known:
            bad.append("%s: skin.js cannot paint kind %r" % (k, kind))
        for opt in ("style", "sleeve", "neck", "length", "fit", "obi", "trim", "lower", "frame", "tint", "gem", "height"):
            v = sh.get(opt)
            if isinstance(v, str) and v not in known and not v.startswith("#"):
                bad.append("%s: skin.js knows no %s %r" % (k, opt, v))
        for opt, v in sh.items():
            if v is True and opt not in known:
                bad.append("%s: skin.js never reads option %r" % (k, opt))
        for p in t["pat"]:
            if p != "solid" and p not in known:
                bad.append("%s: skin.js has no %r pattern" % (k, p))
    check(not bad, "every new garment is well formed and paintable%s" % (": " + "; ".join(bad[:12]) if bad else ""))
    y = set(C.CLOTHES["yukata"]["cover"])
    check({"chest", "abdomen", "back", "pelvis", "buttocks", "thighs"} <= y and C.CLOTHES["yukata"]["slot"] == "outer_top",
          "a yukata covers chest, belly, back, pelvis, buttocks and thighs")
    gear = {"kimono": "f", "montsuki": "m", "miko_vestments": "f", "shrine_vestments": "m", "eboshi": "m", "elder_gown": "f",
            "elder_breastband": "f", "sailor_top": "f", "kanzashi": "f"}
    check(all(C.CLOTHES[k]["g"] == g for k, g in gear.items()), "garments cut for one sex are tagged for it")
    check(all(C.CLOTHES[k]["wealth"][0] >= 2 for k in ("kimono", "montsuki", "elder_state_robe", "elder_gown", "jade_circlet", "gold_diadem",
                                                       "elder_mantle")),
          "silk kimono, state robes, gowns, circlets and diadems are for the well-off")
    check(C.CLOTHES["elder_homespun_robe"]["wealth"][1] <= 1 and "destitute" in C.CLOTHES["elder_homespun_robe"]["tags"],
          "the homespun robe is what the Remnant's poor wear")


def check_old_cultures():
    gold = json.load(open(GOLDEN)) if os.path.exists(GOLDEN) else {}
    diff = [c for c in OLD_CULTURES if fingerprint(c) != gold.get(c)]
    check(not diff, "the older peoples' outfits are exactly what they were%s" % (" (changed: %s)" % ", ".join(diff) if diff else ""))
    only_new = {k for k, t in C.CLOTHES.items() if t["cult"] and set(t["cult"]) <= set(NEW_CULTURES)}
    rng = random.Random(9)
    worn = collections.Counter()
    for c in OLD_CULTURES:
        for _ in range(250):
            o = C.make_outfit(rng, rng.choice("mf"), fp_tags(rng), rng.choice(PROFESSIONS + [None]), c, rng.randint(0, 4),
                              rng.choice(SEASONS), rng.random() < 0.5, age=rng.choice([8, 16, 30, 60]))
            worn.update(k for k in map(key_of, o.values()) if k in only_new)
        for _ in range(60):
            worn.update(k for k in map(key_of, C.nightwear_set(rng, rng.choice("mf"), 30, 3, c).values()) if k in only_new)
            k = C.pick(rng.choice(C.SLOTS), rng, rng.choice("mf"), fp_tags(rng), None, c, rng.randint(0, 4))
            if k in only_new:
                worn[k] += 1
    check(not worn, "nobody of the older peoples wears a kimono, a keeper's robe or any other neo or elder garment%s"
          % (" (%s)" % dict(worn) if worn else ""))
    check(all(not C.fits_culture(k, C.CLOTHES[k], c) for k in only_new for c in OLD_CULTURES),
          "... and the dress code itself keeps them out")


def check_everyday(culture):
    folk = people(culture, 40, "everyday-" + culture)
    rng = random.Random("everyday-" + culture)
    bad = []
    warmth = collections.defaultdict(list)
    n = 0
    for sex, tags in folk:
        for wt in range(5):
            for season in SEASONS:
                for age in (6, 11, 15, 19, 30, 48, 75):
                    o = C.make_outfit(rng, sex, tags, None, culture, wt, season, False, age=age)
                    n += 1
                    warmth[season].append(C.outfit_warmth(o))
                    for p in problems(o, culture, sex, age, False, None):
                        bad.append("%s %s%d w%d %s: %s" % (culture, sex, age, wt, season, p))
    check(not bad, "%s: %d everyday outfits (both sexes, wealth 0-4, every season, ages 6-75) complete, decent and %s dress%s"
          % (culture, n, culture, (": " + "; ".join(bad[:6]) + (" (+%d)" % (len(bad) - 6) if len(bad) > 6 else "")) if bad else ""))
    mean = {s: sum(v) / len(v) for s, v in warmth.items()}
    check(mean["winter"] >= 1.55 and mean["winter"] - mean["summer"] >= 0.3,
          "%s: dressed for the weather (outfit warmth summer %.2f, spring %.2f, autumn %.2f, winter %.2f)"
          % (culture, mean["summer"], mean["spring"], mean["autumn"], mean["winter"]))


def check_work(culture):
    from sentient.sim.npcs import STATION_PROF, GENERIC_JOBS
    trades = sorted(set(PROFESSIONS) | set(STATION_PROF.values()) | set(GENERIC_JOBS.values()))
    folk = people(culture, 16, "work-" + culture)
    rng = random.Random("work-" + culture)
    bad = []
    looks = collections.defaultdict(lambda: [0, 0])
    n = 0
    for occ in trades:
        for sex, tags in folk:
            for wt in (0, 1, 2, 3, 4):
                season = rng.choice(SEASONS)
                age = rng.choice([19, 33, 52, 67])
                o = C.make_outfit(rng, sex, tags, occ, culture, wt, season, True, age=age)
                n += 1
                for p in problems(o, culture, sex, age, True, occ):
                    bad.append("%s %s %s%d w%d: %s" % (culture, occ, sex, age, wt, p))
                want = TRADE_LOOK[culture].get(occ)
                if want:
                    looks[occ][1] += 1
                    looks[occ][0] += bool(want & set(map(key_of, o.values())))
    check(not bad, "%s: work outfits for all %d trades (%d outfits) complete, decent and %s dress%s"
          % (culture, len(trades), n, culture, (": " + "; ".join(bad[:6])) if bad else ""))
    weak = {occ: "%d/%d" % tuple(v) for occ, v in looks.items() if v[0] < 0.9 * v[1]}
    check(not weak, "%s: the trades with clothes of their own are recognisable by them (%s)%s"
          % (culture, ", ".join(sorted(looks)), (" - weak: %s" % weak) if weak else ""))
    # casual clothes never include a uniform
    uni = [k for sex, tags in folk for k in map(key_of, C.make_outfit(rng, sex, tags, None, culture, 2, "spring", False).values())
           if C.CLOTHES[k].get("uniform")]
    check(not uni, "%s: uniforms stay at work (off duty nobody wears vestments or a warden's coat)%s" % (culture, (" " + str(uni)) if uni else ""))


def wafuku(o):
    return C.CLOTHES[key_of(o["outer_top"])].get("kit") == "wafuku"


def check_character():
    rng = random.Random("character")
    neo = people("neo", 60, "character-neo")
    share = {}
    for season in ("summer", "spring", "winter"):
        for band, tiers in (("poor", (0, 1)), ("rich", (3, 4))):
            outs = [C.make_outfit(rng, sex, tags, None, "neo", rng.choice(tiers), season, False, age=rng.choice([17, 26, 38, 55]))
                    for sex, tags in neo for _ in range(3)]
            share[season, band] = sum(map(wafuku, outs)) / len(outs)
    allneo = [C.make_outfit(rng, sex, tags, None, "neo", rng.randint(0, 4), rng.choice(SEASONS), False, age=30) for sex, tags in neo
              for _ in range(4)]
    street = sum(1 for o in allneo if not wafuku(o)) / len(allneo)
    check(street >= 0.6, "the Prefectures dress mostly in street fashion (%d%% of everyday outfits are not wafuku)" % round(street * 100))
    check(share["summer", "poor"] >= 0.15 and share["summer", "rich"] >= 0.2,
          "... with yukata and jinbei in summer (%d%% of the poorer, %d%% of the well-off)"
          % (share["summer", "poor"] * 100, share["summer", "rich"] * 100))
    check(share["spring", "rich"] > share["spring", "poor"] + 0.08 and share["spring", "rich"] <= 0.45,
          "... and kimono for the well-off (spring: %d%% of the well-off, %d%% of the poorer)"
          % (share["spring", "rich"] * 100, share["spring", "poor"] * 100))
    kinds = collections.Counter(key_of(o["outer_top"]) for o in allneo)
    check(len(kinds) >= 12, "... in variety (%d different tops in %d outfits)" % (len(kinds), len(allneo)))
    elder = people("elder", 60, "character-elder")
    outs = [C.make_outfit(rng, sex, tags, None, "elder", rng.randint(0, 4), rng.choice(SEASONS), False, age=rng.choice([17, 30, 50, 70]))
            for sex, tags in elder for _ in range(3)]
    robes = sum(1 for o in outs if one_piece(o)) / len(outs)
    tunics = sum(1 for o in outs if key_of(o["outer_top"]) == "elder_tunic") / len(outs)
    trim = sum(1 for o in outs if C.CLOTHES[key_of(o["outer_top"])]["shape"].get("trim")) / len(outs)
    check(robes >= 0.4 and tunics >= 0.15, "the Remnant wear long robes (%d%%) and long tunics over wrapped trousers (%d%%)"
          % (robes * 100, tunics * 100))
    check(trim >= 0.3, "... in blue and teal trimmed with gold (%d%% of tops have a trim band)" % (trim * 100))
    pal = [o["outer_top"]["col"] for o in outs if key_of(o["outer_top"]) in ("elder_robe", "elder_tunic")]
    blues = sum(1 for c in pal if int(c[5:7], 16) > int(c[1:3], 16) + 20) / max(1, len(pal))
    check(blues >= 0.9, "... deep blue and teal (%d%% of robes and tunics)" % (blues * 100))


def check_kits():
    rng = random.Random("kits")
    folk = people("neo", 30, "kits")
    kimono, bad = 0, []
    for sex, tags in folk:
        for _ in range(12):
            o = C.make_outfit(rng, sex, tags, None, "neo", rng.randint(2, 4), rng.choice(SEASONS), False, age=rng.choice([20, 35, 60]))
            keys = set(map(key_of, o.values()))
            if keys & {"kimono", "montsuki", "yukata"}:
                kimono += 1
                if (keys & {"sneakers", "chunky_sneakers", "high_tops", "baseball_cap", "bomber_jacket", "puffer_jacket", "socks"}):
                    bad.append(sorted(keys))
            if keys & {"tabi_socks", "geta", "zori", "hakama"} and not any(C.CLOTHES[k].get("kit") == "wafuku" and C.CLOTHES[k]["slot"] == "outer_top"
                                                                           for k in keys):
                bad.append(sorted(keys))
    check(kimono > 10 and not bad, "kits hold: a kimono or yukata goes with zori, geta, tabi and a haori - never sneakers or a cap - "
          "and geta, zori, tabi and hakama only with wafuku (%d kimono outfits)%s" % (kimono, (" " + str(bad[:3])) if bad else ""))


def check_nightwear_newborns_shops():
    rng = random.Random("night")
    bad = []
    for c in NEW_CULTURES:
        for _ in range(60):
            sex, age = rng.choice("mf"), rng.choice([5, 14, 30, 70])
            s = C.nightwear_set(rng, sex, age, rng.randint(0, 4), c)
            if "outer_top" not in s or not all(C.fits_culture(key_of(g), tmpl(g), c) for g in s.values()):
                bad.append((c, sorted(map(key_of, s.values()))))
    elder_sleep = {key_of(C.nightwear_set(rng, "f", 30, 2, "elder")["outer_top"]) for _ in range(20)}
    check(not bad and elder_sleep == {"elder_sleeping_robe"}, "nightwear fits the people (the Remnant sleep in linen robes)%s"
          % ((" " + str(bad[:3])) if bad else ""))
    from sentient.life.npc import make_npc, make_child
    ok = True
    for c in NEW_CULTURES:
        mum = make_npc(rng, "m-" + c, None, None, culture=c, sex="f", age=31)
        dad = make_npc(rng, "f-" + c, None, None, culture=c, sex="m", age=33)
        for i in range(6):
            kid = make_child(rng, "k%d-%s" % (i, c), mum, dad, None, None, 0.0)
            o = kid["outfit"]
            ok &= "outer_top" in o and "inner_bottom" in o and all(C.fits_culture(key_of(g), tmpl(g), c) for g in o.values())
            ok &= kid.get("dress_v") == C.DRESS_V
    check(ok, "newborns of the Prefectures and the Remnant are dressed by their people")
    bad = []
    for c in NEW_CULTURES:
        for tier in range(5):
            for slot in C.SLOTS:
                for sex in "fm":
                    for tags in ({"destitute": 1.0, "practical": 0.6}, {"casual": 0.6, "neat": 0.5}, {"elegant": 1.0, "formal": 0.9},
                                 {"trendy": 0.8, "flashy": 0.6}):
                        k = C.pick(slot, rng, sex, tags, None, c, tier, "spring")
                        if k and (not C.fits_culture(k, C.CLOTHES[k], c) or C.CLOTHES[k].get("uniform") or C.CLOTHES[k].get("ctx")):
                            bad.append((c, k))
    check(not bad, "shops of the new peoples stock their clothes (no uniforms, no foreign dress)%s" % ((" " + str(bad[:4])) if bad else ""))


def check_saves():
    from sentient.life.npc import make_npc, NPC
    rng = random.Random("saves")
    generic = {"inner_top": "undershirt", "outer_top": "dress_shirt", "inner_bottom": "briefs", "outer_bottom": "suit_trousers",
               "feet_inner": "socks", "feet_outer": "oxfords"}

    def old_record(culture, nid, prof=None, age=34.0, sex="m"):
        """A record as an older save has it: made before the people had clothes of their own."""
        d = make_npc(rng, nid, None, None, culture=culture, profession=prof, age=age, sex=sex, wealth_tier=2)
        d.pop("dress_v", None)
        work, casual = ({s: C.garment(k, rng, 2) for s, k in generic.items()} for _ in range(2))
        d["wardrobe"] = {"work": work, "casual": casual, "extra": [C.garment("wool_coat", rng, 2)],
                         "sleep": {"outer_top": C.garment("pajama_top", rng, 2)}}
        d["outfit"] = dict(d["wardrobe"]["casual"])
        return json.loads(json.dumps(d))

    ok_all = True
    for c in NEW_CULTURES:
        d = old_record(c, "o1-" + c, "guard" if c == "elder" else "barista")
        n = NPC(copy.deepcopy(d))
        n2 = NPC(copy.deepcopy(d))
        fits = all(C.fits_culture(key_of(g), tmpl(g), c) for g in n.outfit.values()) and \
            all(C.fits_culture(key_of(g), tmpl(g), c) for o in ("work", "casual") for g in n.d["wardrobe"][o].values())
        same = canon(n.outfit) == canon(n2.outfit)
        ok_all &= fits and same and not complete(n.outfit, n.d["sex"]) and n.d.get("dress_v") == C.DRESS_V
        # round trip through a save
        back = NPC(json.loads(json.dumps(n.to_json())))
        ok_all &= canon(back.outfit) == canon(n.outfit) and back.d.get("dress_v") == C.DRESS_V
    check(ok_all, "older saves: the new peoples come back dressed in their own clothes (the same every load), and it survives a save")
    d = old_record("neo", "o2")
    d["outfit"]["jacket"] = C.garment("leather_jacket", rng, 3)          # a jacket someone gave them
    n = NPC(copy.deepcopy(d))
    kept = canon(n.outfit) == canon(d["outfit"])
    d3 = old_record("elder", "o3", sex="f")
    d3["outfit"] = {"inner_bottom": d3["outfit"]["inner_bottom"]}      # stripped to their underwear
    n3 = NPC(copy.deepcopy(d3))
    kept3 = canon(n3.outfit) == canon(d3["outfit"]) and all(C.fits_culture(key_of(g), tmpl(g), "elder") for g in n3.d["wardrobe"]["casual"].values())
    check(kept and kept3 and n.d.get("dress_v") == C.DRESS_V,
          "... but clothes they were given, or having next to nothing on, are left as they are (their wardrobe is renewed)")
    d4 = old_record("neo", "o4")
    d4["corpse"] = {"pos": [0, 0, 0]}
    n4 = NPC(copy.deepcopy(d4))
    d5 = make_npc(rng, "o5", None, None, culture="neo", age=25.0)
    n5 = NPC(copy.deepcopy(d5))
    d6 = make_npc(rng, "o6", None, None, culture="hearth", age=25.0)
    n6 = NPC(copy.deepcopy(d6))
    check(canon(n4.outfit) == canon(d4["outfit"]) and canon(n5.outfit) == canon(d5["outfit"]) and canon(n6.outfit) == canon(d6["outfit"])
          and "dress_v" not in n6.d, "the dead, people dressed by this version and the older peoples are not touched")
    d7 = old_record("elder", "o7", age=0.6)
    d7["outfit"] = C.newborn_outfit(rng, d7["sex"], "hearth")
    d7["wardrobe"] = {"work": d7["outfit"], "casual": d7["outfit"], "extra": []}
    n7 = NPC(json.loads(json.dumps(d7)))
    check(all(C.fits_culture(key_of(g), tmpl(g), "elder") for g in n7.outfit.values()) and "outer_top" in n7.outfit,
          "a baby from an older save gets a newborn's clothes of the Remnant")


# ------------------------------------------------------------------ dressing, lending and growing up (the NPC manager)
class _Obj:
    pass


def manager(privacy="outdoors", home=False, temp=15.0, hour=12.0, night=False):
    """The real NPCManager dressing code around a stand-in session: broadcasts recorded, things dropped kept, a clock."""
    from sentient.sim.npcs import NPCManager
    from sentient.items.inventory import Inventory
    s = _Obj()
    s.sent = []
    s.ground = []
    s.app = _Obj()
    s.app.broadcast = s.sent.append
    s.app.clients = []
    s.player = _Obj()
    s.player.id, s.player.name, s.player.pos, s.player.inv, s.player.hotbar = "player", "Player", [0.0, 64.0, 0.0], Inventory(24), 0
    s.weather = _Obj()
    s.weather.env_at = lambda pos: {"temp_c": temp}
    s.clock = _Obj()
    s.clock.t, s.clock.hour, s.clock.day, s.clock.scale = 1000.0, hour, 1, 1.0
    s.clock.is_night = lambda: night
    s.notify = lambda *a, **k: None
    s.send = lambda *a, **k: None
    s.push_inventory = lambda *a, **k: None
    s.entities = _Obj()
    s.entities.drop = lambda inst, pos, owner=None, **kw: s.ground.append(dict(inst))
    tiles = {}
    s.world = _Obj()
    s.world.get_tile = lambda x, y, z: tiles.get((x, y, z))
    s.world.set_tile = lambda x, y, z, t: tiles.__setitem__((x, y, z), t)
    m = NPCManager.__new__(NPCManager)
    m.s, m.rng, m.active, m.brains, m.engaged = s, random.Random(1), {}, {}, {}
    m.privacy_of = lambda n: privacy
    m._in_own_home = lambda n: home
    m.hear_noise = lambda *a, **k: None
    return m


def person(nid, culture="hearth", sex=None, age=30.0, prof=None, seed=1, wt=2):
    """A person as the game has them: a generated record written out and read back."""
    from sentient.life.npc import make_npc, NPC
    d = make_npc(random.Random(seed), nid, None, None, culture=culture, sex=sex, age=age, profession=prof, wealth_tier=wt)
    return NPC(json.loads(json.dumps(d)))


def looks(m, n):
    return sum(1 for x in m.s.sent if x.get("t") == "npc_look" and x.get("id") == n.id)


def seeds_of(o):
    vals = o.values() if isinstance(o, dict) else (o or [])
    return [g.get("seed") for g in vals if isinstance(g, dict)]


def holdings(people, m):
    """Every garment of these people, the player and the ground, by seed: {seed: [where...]}, and what is doubled."""
    where, doubled = collections.defaultdict(list), []
    for n in people:
        worn = seeds_of(n.outfit)
        pockets = [g.get("seed") for g in n.inv.slots if g and str(g.get("k", "")).startswith("cloth:")]
        kept = set()
        for o in (n.d.get("wardrobe") or {}).values():
            kept.update(seeds_of(o))
        for sd in set(worn) | set(pockets) | kept:
            where[sd].append(n.id)
        for sd in set(pockets):
            if pockets.count(sd) > 1 or sd in worn:
                doubled.append((n.name, sd, "worn and in a pocket" if sd in worn else "twice in the pockets"))
        if len(set(worn)) < len(worn):
            doubled.append((n.name, "worn twice"))
    for g in m.s.player.inv.slots:
        if g and str(g.get("k", "")).startswith("cloth:"):
            where[g.get("seed")].append("player")
    ground = getattr(m.s, "ground", None)
    if ground is None:
        ground = [e.item for e in getattr(m.s.entities, "items", {}).values()]
    for g in ground:
        if str(g.get("k", "")).startswith("cloth:"):
            where[g.get("seed")].append("ground")
    doubled += [(sd, w) for sd, w in where.items() if len(w) > 1]
    return where, doubled


def check_newborns_grow():
    from sentient.life.npc import make_npc, make_child, NPC
    rng = random.Random("newborns")
    bad, style = [], collections.defaultdict(set)
    m = manager()
    for c in OLD_CULTURES + NEW_CULTURES:
        mum = make_npc(rng, "m-" + c, None, None, culture=c, sex="f", age=29)
        dad = make_npc(rng, "f-" + c, None, None, culture=c, sex="m", age=31)
        for i in range(4):
            kid = NPC(json.loads(json.dumps(make_child(rng, "k%d-%s" % (i, c), mum, dad, None, None, 0.0))))
            o, ex = kid.outfit, kid.modesty_exposure()
            style[c].add(tuple(sorted(map(key_of, o.values()))))
            sch = {"night": False, "working": False, "meal": False, "evening": False, "h": 12.0}
            if ex > 0.1 or not {"outer_top", "outer_bottom", "inner_bottom"} <= set(o) or m.outfit_mismatch(kid, sch) is not None:
                bad.append((c, kid.sex, round(ex, 2), sorted(map(key_of, o.values()))))
            for g in o.values():
                if not C.fits_culture(key_of(g), tmpl(g), c) or not C.age_ok(key_of(g), 0.0) or tmpl(g)["g"] not in ("u", kid.sex):
                    bad.append((c, key_of(g)))
    check(not bad, "newborns of every people are dressed decently in their own people's baby clothes, and the modesty rule "
                   "agrees (exposure at most 0.10, nothing to see to)%s" % ((" " + str(bad[:4])) if bad else ""))
    neo = {k for s in style["neo"] for k in s}
    elder = {k for s in style["elder"] for k in s}
    old = {k for c in OLD_CULTURES for s in style[c] for k in s}
    check({"jinbei_top", "jinbei_shorts"} <= neo and {"elder_tunic", "elder_leggings", "elder_smallclothes"} <= elder
          and {"tunic", "baby_leggings"} <= old and not (old & {"jinbei_top", "elder_tunic"}),
          "... in the style of their people (a jinbei in the Prefectures, a long tunic over leggings in the Remnant, a tunic "
          "over soft leggings among the older peoples)")
    # growing into a child's clothes at two (and nothing grows before)
    bad, grown, kept_gift = [], 0, 0
    for c in ("hearth", "meridian", "neo", "elder"):
        mum = make_npc(rng, "gm-" + c, None, None, culture=c, sex="f", age=30)
        dad = make_npc(rng, "gd-" + c, None, None, culture=c, sex="m", age=32)
        for i in range(3):
            m = manager()
            kid = NPC(json.loads(json.dumps(make_child(rng, "g%d-%s" % (i, c), mum, dad, None, None, 0.0))))
            baby_seeds = set(seeds_of(kid.outfit))
            gift = C.garment({"neo": "hanten", "elder": "elder_hooded_cloak"}.get(c, "raincoat"), rng, 2)
            kid.outfit["jacket"] = gift                      # something given to them, worn over their baby clothes
            kid.age = 1.9
            early = m.outgrow(kid)
            kid.age = 2.05
            v0 = kid.d.get("app_v", 0)
            ok = m.outgrow(kid)
            wd = kid.d["wardrobe"]
            o = kid.outfit
            grown += ok
            pocket = [g.get("seed") for g in kid.inv.slots if g]
            kept_gift += gift["seed"] in set(seeds_of(o)) | set(pocket)
            if early or not ok or C.is_newborn_set(wd.get("casual")) or complete(o, kid.sex) or C.modesty_state(o) > 0.1 \
                    or not all(C.age_ok(key_of(g), 2.05) and C.fits_culture(key_of(g), tmpl(g), c) for g in o.values()) \
                    or baby_seeds & (set(seeds_of(o)) | set(pocket)) or kid.d.get("app_v", 0) <= v0 or looks(m, kid) != 1 \
                    or m.outgrow(kid):
                bad.append((c, early, ok, sorted(map(key_of, o.values()))))
    check(not bad and grown == 12, "at two a baby grows into a small child's wardrobe of their people (complete, decent, right for "
                                   "their age), changes into it at once - the look sent - and leaves the baby clothes behind; not a "
                                   "day before%s" % ((" " + str(bad[:3])) if bad else ""))
    check(kept_gift == 12, "... and what they were given to wear stays theirs - on, or in their pockets if their new clothes "
                           "have one of their own (%d of 12)" % kept_gift)
    # school clothes are grown out of too (the Prefectures' sailor blouse is for the young)
    m = manager()
    girl = person("sch", "neo", sex="f", age=15, seed=4)
    girl.d["wardrobe"]["casual"]["outer_top"] = C.garment("sailor_top", rng, 1)
    girl.age = 21.5
    young = m.outgrow(girl)
    girl.age = 22.1
    check(not young and m.outgrow(girl) and all(C.age_ok(key_of(g), 22.1) for o in ("work", "casual") for g in girl.d["wardrobe"][o].values()),
          "school clothes are grown out of at 22 (a new wardrobe for a grown-up), not before")
    # older saves: a baby in an older version's newborn set (a tunic over underwear) gets something over the legs; a toddler
    # of the new peoples dressed like any child keeps a child's wardrobe (and is not undressed into baby clothes)
    old = make_npc(rng, "ob1", None, None, culture="iron", sex="m", age=0.8)
    old["outfit"] = {"inner_bottom": C.garment("briefs", rng, 1), "outer_top": C.garment("tunic", rng, 1)}
    old["wardrobe"] = {"work": dict(old["outfit"]), "casual": dict(old["outfit"]), "extra": []}
    a, b = NPC(json.loads(json.dumps(old))), NPC(json.loads(json.dumps(old)))
    check(a.modesty_exposure() <= 0.1 and canon(a.outfit) == canon(b.outfit) and "outer_bottom" in a.d["wardrobe"]["casual"]
          and canon(a.outfit) == canon(a.d["wardrobe"]["casual"]),
          "older saves: a baby born in an older version in a tunic over underwear gets leggings (the same every load) - "
          "decent at last (%.2f)" % a.modesty_exposure())
    tot = make_npc(rng, "ob2", None, None, culture="neo", sex="f", age=1.5)
    tot.pop("dress_v", None)
    gen = {"inner_top": "undershirt", "outer_top": "hoodie", "inner_bottom": "panties", "outer_bottom": "jeans", "feet_inner": "socks",
           "feet_outer": "sneakers"}
    tot["wardrobe"] = {"work": {sl: C.garment(k, rng, 2) for sl, k in gen.items()}, "casual": {sl: C.garment(k, rng, 2) for sl, k in gen.items()},
                       "extra": []}
    tot["outfit"] = dict(tot["wardrobe"]["casual"])
    t = NPC(json.loads(json.dumps(tot)))
    check(not C.is_newborn_set(t.outfit) and t.modesty_exposure() <= 0.1 and not complete(t.outfit, "f")
          and all(C.fits_culture(key_of(g), tmpl(g), "neo") for g in t.outfit.values()),
          "... and a toddler of the Prefectures from an older save, dressed like any child, gets a child's wardrobe of their "
          "people - never a baby's set that leaves them half-dressed (%.2f)" % t.modesty_exposure())


def check_no_losses():
    rng = random.Random("losses")
    # cover_up at home with something bought in the pocket (it used to vanish as the wardrobe went on)
    m = manager(privacy="home", home=True)
    n = person("a", "neo", sex="m", seed=11)
    for sl in ("outer_top", "outer_bottom", "jacket"):
        n.outfit.pop(sl, None)
    bought = C.garment("cargo_trousers", rng, 2)
    n.inv.add(bought)
    m.cover_up(n)
    where, dbl = holdings([n], m)
    check(n.modesty_exposure() <= 0.2 and where.get(bought["seed"]) == [n.id] and not dbl,
          "dressing at home from the wardrobe keeps what they had bought (in their pockets) - nothing lost, nothing doubled")
    # bought clothes worn, then the change into work clothes, everyday clothes, bed and the morning: always kept
    m = manager()
    n = person("b", "elder", sex="f", prof="baker", seed=12)
    cloak, hat = C.garment("elder_hooded_cloak", rng, 2), C.garment("mountain_hood", rng, 1)
    n.inv.add(cloak)
    n.outfit.pop("jacket", None)
    n.outfit.pop("outer_top", None)
    m.cover_up(n)
    n.outfit["hat"] = hat
    trail = []
    for kind in ("work", "casual", "sleep", "casual", "sleep", "work"):
        m.change_outfit(n, kind)
        where, dbl = holdings([n], m)
        trail.append(bool(where.get(cloak["seed"]) == [n.id] and where.get(hat["seed"]) == [n.id] and not dbl))
    check(all(trail), "a bought cloak and a found hat survive every change - work, everyday, two nights and mornings (%s)" % trail)
    # lending a jacket: it leaves the giver's wardrobe for good, so it is never put on (and lent) again
    m = manager()
    giver = person("g", "neo", sex="m", seed=21)
    taker = person("t", "neo", sex="m", seed=22)
    jk = C.garment("hanten", rng, 2)
    giver.outfit["jacket"] = jk
    for o in ("work", "casual"):
        giver.d["wardrobe"][o]["jacket"] = jk
    taker.outfit.pop("jacket", None)
    m.active = {giver.id: giver, taker.id: taker}
    g = m.give_clothes(giver, taker.id)
    for kind in ("work", "casual", "warm"):
        m.change_outfit(giver, kind)
    where, dbl = holdings([giver, taker], m)
    check(g is not None and g["seed"] == jk["seed"] and where.get(jk["seed"]) == [taker.id] and not dbl,
          "a jacket lent off someone's back is the receiver's alone - changing at home, the giver never puts it on (or lends "
          "it) again")
    # ... and the player can't farm copies: three rounds of being offered something, the giver changing in between
    m = manager()
    kind_one = person("k", "elder", sex="m", prof="blacksmith", seed=23)
    tabard = C.garment("elder_tabard", rng, 2)
    for o in ("work", "casual"):
        kind_one.d["wardrobe"][o]["jacket"] = tabard
    kind_one.outfit["jacket"] = tabard
    m.active = {kind_one.id: kind_one}
    got = []
    for _ in range(3):
        g = m.give_clothes(kind_one, "player")
        if g:
            got.append(g["seed"])
        m.change_outfit(kind_one, "work")
        m.change_outfit(kind_one, "casual")
    where, dbl = holdings([kind_one], m)
    check(got.count(tabard["seed"]) == 1 and where.get(tabard["seed"]) == ["player"] and not dbl,
          "offered to the player again and again, a tabard is handed over once - the giver doesn't put it back on after "
          "changing (it used to come back from the wardrobe, copy after copy)")
    # full pockets: a lent garment goes straight on; a garment taken off by the admin panel lands at their feet; the
    # player's gift stays with the player
    m = manager()
    giver = person("g2", "elder", sex="f", seed=24)
    taker = person("t2", "elder", sex="f", seed=25)
    spare = C.garment("elder_hooded_cloak", rng, 2)
    giver.inv.add(spare)
    taker.outfit.pop("jacket", None)
    for i in range(taker.inv.size):
        taker.inv.slots[i] = {"k": "stick", "n": 1}
    m.active = {giver.id: giver, taker.id: taker}
    g = m.give_clothes(giver, taker.id)
    where, dbl = holdings([giver, taker], m)
    check(g is not None and (taker.outfit.get("jacket") or {}).get("seed") == spare["seed"] and where.get(spare["seed"]) == [taker.id]
          and not dbl, "lent to someone whose pockets are full, it goes straight on (it used to vanish)")
    m.privacy_of = lambda n: "outdoors"
    m.detail = lambda nid: {}
    m._perceive = lambda n, now: None
    m._admin(None, {"id": taker.id, "op": "toggle_slot", "slot": "outer_top"})
    top = [g for g in m.s.ground if g.get("slot") == "outer_top"]
    check(len(top) == 1 and "outer_top" not in taker.outfit, "taken off by the admin panel with full pockets, a top lands at their feet")
    m.s.player.inv.add(C.garment("tshirt", rng, 1))
    m.wont_stop_for_player = lambda n: True
    m.rel_view = lambda n: {}
    m.player_talk = lambda *a, **k: None
    taker.pos = [0.0, 64.0, 1.0]
    sl = next(i for i, g in enumerate(m.s.player.inv.slots) if g and g["k"] == "cloth:tshirt")
    m._player_action(None, {"id": taker.id, "a": "give", "slot": sl})
    check(any(g and g["k"] == "cloth:tshirt" for g in m.s.player.inv.slots) and not any(g and g.get("k") == "cloth:tshirt" for g in taker.inv.slots),
          "a gift for someone whose hands are full stays with the player")
    # their own clothes, taken off them and carried, go back to the wardrobe when they tidy their pockets - never into a
    # chest as well (where anyone could take a copy)
    m = manager()
    n = person("s", "hearth", sex="m", seed=26)
    own = n.outfit.pop("outer_top")
    n.inv.add(own)
    m.put_in_storage(n, {"p": [0, 64, 0]})
    chest = m.s.world.get_tile(0, 64, 0)["inv"]
    check(not any(g and g.get("seed") == own["seed"] for g in chest) and not any(g and g.get("seed") == own["seed"] for g in n.inv.slots)
          and own["seed"] in seeds_of(n.d["wardrobe"]["casual"]), "their own clothes carried in a pocket go back to the wardrobe, not "
                                                                    "into a chest as a second copy")
    # and a long random walk through every way clothes move: nothing is ever lost or doubled
    m = manager(privacy="home", home=True, temp=0.0)
    folk = [person("w%d" % i, c, seed=40 + i, prof=p) for i, (c, p) in enumerate((("neo", "barista"), ("elder", "guard"), ("hearth", None),
                                                                                    ("meridian", "clerk")))]
    m.active = {n.id: n for n in folk}
    ever, bad, ops = set(), [], collections.Counter()
    for n in folk:
        n.d["wardrobe"]["extra"] = n.d["wardrobe"].get("extra") or [C.garment("wool_coat" if n.d["culture"] != "elder" else "elder_mountain_cloak", rng, 2)]
    for step in range(600):
        n = rng.choice(folk)
        op = rng.choice(["strip", "gift", "work", "casual", "sleep", "warm", "cover", "lend", "to_player", "store", "away_cover"])
        ops[op] += 1
        if op == "strip":                             # down to their underwear, into their pockets (as the admin panel does)
            for sl in [s for s in n.outfit if s not in ("inner_top", "inner_bottom")]:
                m._stow(n, n.outfit[sl])
                n.outfit = {k: v for k, v in n.outfit.items() if k != sl}
        elif op == "gift":
            n.inv.add(C.garment(rng.choice(["tshirt", "jeans", "beanie", "raincoat", "sweater", "elder_tunic", "kimono", "socks"]), rng, 2))
        elif op in ("work", "casual", "sleep", "warm"):
            m.change_outfit(n, op)
        elif op == "cover":
            m.cover_up(n)
        elif op == "away_cover":
            m._in_own_home = lambda x: False
            m.cover_up(n)
            m._in_own_home = lambda x: True
        elif op == "lend":
            o = rng.choice([x for x in folk if x is not n])
            m.give_clothes(n, o.id)
        elif op == "to_player":
            m.give_clothes(n, "player")
        elif op == "store":
            m.put_in_storage(n, {"p": [step, 64, 0]})
        where, dbl = holdings(folk, m)
        chests = []
        for x in range(step + 1):
            t = m.s.world.get_tile(x, 64, 0)
            chests += [g.get("seed") for g in (t or {}).get("inv", []) if g and str(g.get("k", "")).startswith("cloth:")]
        here = set(where) | set(chests)
        lost = ever - here
        ever |= here
        if dbl or lost or len(chests) != len(set(chests)) or set(chests) & set(where):
            bad.append((step, op, dbl[:2], len(lost)))
            break
    check(not bad, "600 random steps of stripping, gifts, changes of every kind, dressing at home and away, lending to people and "
                   "the player and tidying pockets: no garment ever lost or doubled%s" % ((" " + str(bad)) if bad else ""))


def check_age_rules():
    rng = random.Random("ages")
    m = manager()
    aunt = person("aunt", "meridian", sex="f", age=34, seed=31)
    girl = person("girl", "meridian", sex="f", age=9, seed=32)
    for sl in ("outer_top", "outer_bottom", "jacket"):
        girl.outfit.pop(sl, None)
    aunt.outfit.pop("jacket", None)
    for k in ("cocktail_dress", "mini_skirt", "lace_bra"):
        aunt.inv.add(C.garment(k, rng, 1))
    m.active = {aunt.id: aunt, girl.id: girl}
    none_fit = m.spare_garment(aunt, girl, take=False)
    aunt.inv.add(C.garment("tshirt", rng, 1))
    fits = m.spare_garment(aunt, girl, take=False)
    check(none_fit is None and fits is not None and key_of(fits) == "tshirt",
          "nobody lends a child grown-up or flirtatious clothes - only what is right for them (a T-shirt, not a cocktail dress)")
    girl.inv.add(C.garment("mini_skirt", rng, 1))
    girl.percepts = [{"kind": "item", "id": "e1", "item": C.garment("lace_bra", rng, 1), "pos": [0, 64, 3], "dist": 3.0},
                     {"kind": "item", "id": "e2", "item": C.garment("heels", rng, 1), "pos": [0, 64, 2], "dist": 2.0}]
    girl.wallet = 0.0
    m.dress_spot = lambda n: None
    src = m.clothes_source(girl)
    before = canon(girl.outfit)
    m.cover_up(girl)
    check(src is None and not m.pocket_clothes(girl) and canon(girl.outfit) == before,
          "a child never goes for lingerie or heels lying about, nor puts on a mini skirt from their pocket (%s)" % (src,))
    man = person("man", "hearth", sex="m", age=40, seed=33)
    man.outfit = {"inner_bottom": C.garment("briefs", rng, 1), "outer_top": C.garment("tunic", rng, 1)}
    man.inv.add(C.garment("long_skirt", rng, 1))
    skirt_on = m.cover_up(man) and "outer_bottom" in man.outfit
    man.inv.add(C.garment("work_trousers", rng, 1))
    trousers_on = m.cover_up(man) and key_of(man.outfit.get("outer_bottom", {"k": "cloth:x"})) == "work_trousers"
    check(not skirt_on and trousers_on, "clothes go on only if they are cut for the wearer (a man skips the skirt in his pocket and "
                                        "puts on the trousers)")


def check_nightwear_and_looks():
    from sentient.ai import actions as A
    from sentient.ai.brain import Brain
    rng = random.Random("night")
    bad, n_people = [], 0
    for c in ("hearth", "meridian", "neo", "elder"):
        for i in range(6):
            m = manager(night=True, hour=22.5)
            n = person("n%d-%s" % (i, c), c, prof=rng.choice([None, "baker", "clerk", "farmer"]), seed=50 + i, age=rng.choice([8, 30, 60]))
            m.active = {n.id: n}
            m.brains[n.id] = Brain(n)
            n.d["sched"] = {"wake": 6.5, "bed": 21.5, "work": (8.0, 17.0)}
            n_people += 1
            gift = C.garment("beanie" if c != "elder" else "mountain_hood", rng, 1)
            n.outfit["hat"] = gift
            day_own = {k: v.get("seed") for k, v in n.outfit.items() if k not in ("inner_top", "inner_bottom", "hat")}
            bed = {"p": [0, 64, 0], "f": 0}
            sl = A.Sleep(anchor=bed)
            sl.a = bed
            v0, l0 = n.d.get("app_v", 0), looks(m, n)
            sl.on_arrive(n, m)
            night1 = C.in_nightwear(n.outfit)
            sent = n.d.get("app_v", 0) > v0 and looks(m, n) == l0 + 1
            stowed = any(g and g.get("seed") == gift["seed"] for g in n.inv.slots)
            put_away = {k: v.get("seed") for k, v in (n.d["wardrobe"].get("_day") or {}).items()} == day_own
            sl.on_arrive(n, m)                           # back to bed later in the night: nothing changes, nothing is sent
            again = looks(m, n) == l0 + 1 and {k: v.get("seed") for k, v in (n.d["wardrobe"].get("_day") or {}).items()} == day_own
            # still night: getting up for a drink, they stay as they are
            sl.t = 0.0
            n.body.energy = 1.0
            sl.perform(n, m, 0.05)
            stays = C.in_nightwear(n.outfit)
            # morning: the sun is up and so are they - up from bed, straight into the day's clothes
            m.s.clock.is_night = lambda: False
            m.s.clock.hour = 7.0
            sl.t = 25.0
            sl.perform(n, m, 0.05)
            sch = m.brains[n.id].schedule(m)
            dressed = not C.in_nightwear(n.outfit) and n.modesty_exposure() <= 0.2 and n.d.get("dressed_for") == "casual"
            if not (night1 and sent and stowed and put_away and again and stays and dressed and m.outfit_mismatch(n, sch) is None):
                bad.append((c, i, night1, sent, stowed, put_away, again, stays, dressed))
    check(not bad, "everyone changes into their nightwear for bed - the look sent to the browser - with their day clothes put away "
                   "and what they were given into their pockets; back to bed, nothing changes; up in the night, they stay as they "
                   "are; up in the morning, they are dressed at once (%d people)%s" % (n_people, (" " + str(bad[:3])) if bad else ""))
    # up and about in nightwear by day (back from a reload, woken in the night): getting dressed comes first - into work
    # clothes in working hours
    m = manager(hour=10.0)
    n = person("late", "hearth", prof="clerk", seed=61)
    m.brains[n.id] = Brain(n)
    n.d["sched"] = {"wake": 6.5, "bed": 21.5, "work": (8.0, 17.0)}
    m.change_outfit(n, "sleep")
    m.s.clock.day = 2                                   # a working day
    sch = m.brains[n.id].schedule(m)
    need = m.outfit_mismatch(n, sch)
    m.s.clock.hour, m.s.clock.day = 19.0, 5             # the rest day evening, before bed
    sch2 = m.brains[n.id].schedule(m)
    need2 = m.outfit_mismatch(n, sch2)
    m.s.clock.hour = 23.0
    m.s.clock.is_night = lambda: True
    need3 = m.outfit_mismatch(n, m.brains[n.id].schedule(m))
    check(need and need[1] == "work" and need[0] >= 0.95 and need2 and need2[1] == "casual" and need2[0] >= 0.95 and need3 is None,
          "up and about in nightwear by day, getting dressed comes before the day's errands (work clothes in working hours, "
          "else everyday clothes) - and at night it can wait (%s, %s, %s)" % (need, need2, need3))
    # a nap by day is taken in day clothes; the morning after sunrise, before their hour, too - no changing in and out
    m = manager(hour=14.0)
    n = person("nap", "neo", seed=62)
    m.brains[n.id] = Brain(n)
    n.d["sched"] = {"wake": 6.5, "bed": 21.5, "work": (8.0, 17.0)}
    nap = A.Sleep(anchor={"p": [0, 64, 0], "f": 0})
    nap.a = {"p": [0, 64, 0], "f": 0}
    nap.on_arrive(n, m)
    m.s.clock.hour = 5.5
    nap.on_arrive(n, m)
    check(not C.in_nightwear(n.outfit) and looks(m, n) == 0, "a nap by day - or back to bed after sunrise before their hour - is taken in "
                                                            "day clothes (nothing changed, nothing sent)")
    # every kind of change is sent to the browser (a new look version and an npc_look), and only a real change
    m = manager(temp=-5.0, privacy="home", home=True)
    n = person("lk", "hearth", prof="baker", seed=63)
    n.d["wardrobe"]["extra"] = [C.garment("wool_coat", rng, 2)]
    res = []
    for kind in ("work", "work", "casual", "warm", "warm", "sleep", "casual"):
        v0, l0, k0 = n.d.get("app_v", 0), looks(m, n), canon(n.outfit)
        m.change_outfit(n, kind)
        changed = canon(n.outfit) != k0
        res.append((kind, changed, n.d.get("app_v", 0) - v0, looks(m, n) - l0))
    n.outfit = {k: v for k, v in n.outfit.items() if k in ("inner_top", "inner_bottom")}
    v0, l0 = n.d.get("app_v", 0), looks(m, n)
    m.cover_up(n)
    res.append(("cover_up", True, n.d.get("app_v", 0) - v0, looks(m, n) - l0))
    check(all((d == 1 and s == 1) if ch else (d == 0 and s == 0) for _, ch, d, s in res) and sum(ch for _, ch, _, _ in res) >= 5,
          "every change of clothes - work, everyday, the winter layer, nightwear, dressing at home - sends the new look, and "
          "only a real change does (%s)" % res)


def check_warm_layers():
    rng = random.Random("warm")
    folk = people("neo", 40, "warm-neo")
    m = manager(temp=-6.0)
    worn, broke, asked_in_vain = 0, [], 0
    sch = {"night": False, "working": False, "meal": False, "evening": False, "h": 12.0}
    from sentient.life.npc import NPC, make_npc
    for i, (sex, _tags) in enumerate(folk):
        for j in range(8):
            d = make_npc(rng, "wn%d-%d" % (i, j), None, None, culture="neo", sex=sex, age=rng.choice([20, 35, 60]), wealth_tier=rng.randint(2, 4))
            n = NPC(json.loads(json.dumps(d)))
            if not (n.d["wardrobe"].get("extra") and C._sole_kit(n.outfit)):
                continue
            need = m.outfit_mismatch(n, sch)
            before = canon(n.outfit)
            m.change_outfit(n, "warm")
            worn += 1
            if need is not None and need[1] == "warm" and canon(n.outfit) == before:
                asked_in_vain += 1
            for p in problems(n.outfit, "neo", n.sex, n.age, False, None):
                if "robe" in p or "without" in p:
                    broke.append(p)
    hearth = person("wh", "hearth", seed=71)
    hearth.d["wardrobe"]["extra"] = [C.garment("wool_coat", rng, 2)]
    hearth.outfit.pop("jacket", None)
    m.change_outfit(hearth, "warm")
    check(worn >= 10 and not broke and not asked_in_vain and key_of(hearth.outfit.get("jacket", {"k": "cloth:x"})) == "wool_coat",
          "in the cold, the winter layer goes on only where the kit rules allow (no blazer, puffer or cap over a kimono: %d kimono and "
          "robe wearers), nobody is sent to the wardrobe for a layer they won't put on, and the older peoples still wrap up%s"
          % (worn, (" " + str(broke[:3])) if broke else ""))


def check_wardrobe_chests():
    from sentient.sim.interact import Interact
    from sentient.world import blocks as B
    wb = next(i for i in range(len(B.FURNITURE)) if B.FURNITURE[i] == "wardrobe")
    it = Interact.__new__(Interact)
    it.s = _Obj()
    it.s.world = _Obj()
    towns = {"t1": "neo", "t2": "elder", "t3": "frost"}
    it.s.world.plot_culture = lambda key: towns.get(str(key).split(":", 1)[0])
    bad, n = [], 0
    for tid, cult in towns.items():
        for i in range(25):
            e = {"key": "%s:%d" % (tid, i), "kind": "house", "tier": 1 + i % 4}
            for g in it._loot(e, wb, None, random.Random("%s%d" % (tid, i))):
                n += 1
                if not C.fits_culture(key_of(g), tmpl(g), cult):
                    bad.append((cult, key_of(g)))
    check(n > 100 and not bad, "a wardrobe chest holds the clothes of the people whose town it stands in (%d garments in the Prefectures, "
                               "the Remnant and the north)%s" % (n, (" " + str(bad[:4])) if bad else ""))


class FakeWS:
    def __init__(self):
        self.out = []

    def send_json(self, m):
        self.out.append(m)

    def send_text(self, t):
        pass


def check_live(seed=777):
    """The live simulation: the people of a Prefectures town and of the Remnant's valley, woken around the player, wear
    their own clothes through an evening, a night and a morning (changing for bed and for work), and are dressed
    exactly the same after a save and a reload."""
    import shutil
    import tempfile
    from sentient.app import App
    data = tempfile.mkdtemp(prefix="clothes_")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Clothes", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)

        def join():
            s = app.session
            s.stop()
            conn = app.connect(FakeWS())
            s._handle(conn, {"t": "join"})
            s.player.body.god = True
            return s, conn

        def go(s, town):
            w, cx, cz = s.world, int(town["x"]) >> 4, int(town["z"]) >> 4
            for dx in range(-4, 5):
                for dz in range(-4, 5):
                    w.request(cx + dx, cz + dz)
            for dx in range(-4, 5):
                for dz in range(-4, 5):
                    w.wait_chunk(cx + dx, cz + dz, 30)
            y = w.surface_y(int(town["x"]), int(town["z"])) or 80
            s.player.pos = [town["x"] + 0.5, y + 1.5, town["z"] + 0.5]

        s, conn = join()
        seen, bad, changes, last = collections.defaultdict(set), [], collections.Counter(), {}

        def sample(cult):
            for n in s.npcs.active.values():
                if n.d.get("culture") != cult or not n.alive:
                    continue
                seen[cult].add(n.id)
                for g in n.outfit.values():
                    k = key_of(g)
                    if k not in C.CLOTHES or not C.fits_culture(k, C.CLOTHES[k], cult):
                        bad.append((cult, n.name, k))
                sig = tuple(sorted((sl, g.get("seed")) for sl, g in n.outfit.items()))
                if n.id in last and last[n.id] != sig:
                    changes[cult] += 1
                last[n.id] = sig

        towns = {}
        for cult in NEW_CULTURES:
            town = max((t for t in s.towns if t["culture"] == cult and not t["destroyed"]), key=lambda t: t.get("sim_npcs", 0), default=None)
            if town is None:
                check(False, "the test world has a %s town" % cult)
                continue
            towns[cult] = town
            go(s, town)
            for hour, n_ticks in ((None, 600), ("22.5", 1800), ("7.2", 1500)):
                if hour:
                    s._handle(conn, {"t": "chat", "text": "/time " + hour})
                for i in range(n_ticks):
                    s._tick(0.05)
                    if i % 100 == 0:
                        sample(cult)
        check(all(len(seen[c]) >= 5 for c in towns) and not bad,
              "live: %s people of the Prefectures and %d of the Remnant woken around the player wore nothing but their own "
              "people's clothes through an evening, a night and a morning%s"
              % (len(seen["neo"]), len(seen["elder"]), (" (foreign: %s)" % bad[:4]) if bad else ""))
        check(sum(changes.values()) > 0, "... changing for bed and for work as they went (%d changes of outfit seen)" % sum(changes.values()))
        # a save and a reload: the people of the last town, dressed exactly the same
        before = {n.id: canon(n.outfit) for n in s.npcs.active.values() if n.alive and n.d.get("culture") in NEW_CULTURES}
        app.unload()
        app.load_world("Clothes")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join()
        if "elder" in towns:
            go(s, towns["elder"])
        for _ in range(40):
            for _ in range(25):
                s._tick(0.05)
            if sum(1 for nid in before if nid in s.npcs.active) >= len(before) * 0.8:
                break
        back = {nid: canon(s.npcs.active[nid].outfit) for nid in before if nid in s.npcs.active}
        differ = [nid for nid in back if back[nid] != before[nid]]
        check(len(back) >= min(5, len(before)) and not differ,
              "... and after a save and a reload %d of them are back dressed exactly as they were%s"
              % (len(back), (" (changed: %s)" % differ[:4]) if differ else ""))
        # ---- another evening, night and morning, the clock running forward this time (the /time command sets an hour of
        # the same day: going back to 7.2 above turned it back): in bed at night everyone is in their nightwear, every
        # change of clothes is sent to the browser, by mid-morning nobody up and about is still in nightwear, and no
        # garment is ever doubled
        cult = "elder" if "elder" in towns else "neo"
        if cult in towns:
            go(s, towns[cult])
            mgr = s.npcs
            sent = collections.Counter()
            orig = app.broadcast

            def bc(m, _o=orig):
                if m.get("t") == "npc_look":
                    sent[m["id"]] += 1
                return _o(m)
            app.broadcast = bc
            last, unsent, n_changes, in_bed, bare_since, bare_in_bed, doubled = {}, [], 0, set(), {}, {}, []

            def watch():
                nonlocal n_changes
                folk = [n for n in mgr.active.values() if n.alive and n.d.get("culture") == cult]
                for n in folk:
                    sig = tuple(sorted((sl, g.get("seed")) for sl, g in n.outfit.items()))
                    v = n.d.get("app_v", 0)
                    if n.id in last and last[n.id][0] != sig:
                        n_changes += 1
                        if last[n.id][1] == v or last[n.id][2] == sent[n.id]:
                            unsent.append((n.name, sorted(map(key_of, n.outfit.values()))))
                    last[n.id] = (sig, v, sent[n.id])
                    br = mgr.brains.get(n.id)
                    if n.sleeping and br and br.current and br.current.name == "sleep" and mgr.is_night():
                        in_bed.add(n.id)
                        if C.in_nightwear(n.outfit):
                            bare_since.pop(n.id, None)
                        elif s.clock.t - bare_since.setdefault(n.id, s.clock.t) > 10.0:
                            bare_in_bed[n.id] = (n.name, round(s.clock.hour, 2), sorted(map(key_of, n.outfit.values())))
                _, dbl = holdings(folk, mgr)
                doubled.extend(dbl)

            def run(n_ticks):
                for i in range(n_ticks):
                    s._tick(0.05)
                    if i % 20 == 0:
                        watch()
            s._handle(conn, {"t": "chat", "text": "/time 21.0"})
            run(2000)
            d0 = s.clock.day
            s._handle(conn, {"t": "chat", "text": "/time 23.9"})
            while s.clock.day == d0:
                s._tick(0.05)
            s._handle(conn, {"t": "chat", "text": "/time 5.0"})
            run(3600)
            app.broadcast = orig
            folk = [n for n in mgr.active.values() if n.alive and n.d.get("culture") == cult]
            up = [n for n in folk if not n.sleeping and mgr.dress_time(n)]
            late = [(n.name, sorted(map(key_of, n.outfit.values()))) for n in up if C.in_nightwear(n.outfit)]
            check(len(in_bed) >= 5 and not bare_in_bed, "live, a night in the %s town: all %d people asleep in their beds were in their "
                                                       "nightwear%s" % (cult, len(in_bed), (" (not: %s)" % list(bare_in_bed.values())[:3]) if bare_in_bed else ""))
            check(len(up) >= 5 and len(late) <= max(1, len(up) // 20),
                  "... and by %.1fh %d of the %d people up and about are out of it, dressed for the day%s"
                  % (s.clock.hour, len(up) - len(late), len(up), (" (still in it: %s)" % late[:3]) if late else ""))
            check(n_changes >= 10 and not unsent, "... every one of their %d changes of clothes was sent to the browser (a new look "
                                                  "version and the look itself)%s" % (n_changes, (" (not: %s)" % unsent[:3]) if unsent else ""))
            check(not doubled, "... and no garment was ever doubled between them%s" % ((" %s" % doubled[:3]) if doubled else ""))
        app.unload()
    finally:
        shutil.rmtree(data, ignore_errors=True)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        return record()
    t0 = time.time()
    check_catalogue()
    check_old_cultures()
    for c in NEW_CULTURES:
        check_everyday(c)
        check_work(c)
    check_character()
    check_kits()
    check_nightwear_newborns_shops()
    check_saves()
    check_newborns_grow()
    check_no_losses()
    check_age_rules()
    check_nightwear_and_looks()
    check_warm_layers()
    check_wardrobe_chests()
    if "quick" not in sys.argv[1:]:
        check_live()
    print(("SOME CHECKS FAILED" if FAILS else "all culture clothing checks passed") + " in %.0fs" % (time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
