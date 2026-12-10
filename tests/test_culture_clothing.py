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
  * in the live simulation (a world with a Prefectures town and a Remnant valley) the people woken around the
    player wear nothing but their own people's clothes through an evening, a night and a morning, change for bed
    and work, and are dressed exactly the same after a save and a reload (skip this part with "quick");
  * the older peoples are unchanged: they never wear a neo or elder garment, and their outfits are exactly what
    they were before the generation-2 clothes were added (a fingerprint of thousands of seeded outfits,
    tests/golden_clothes.json; re-record with "record" only when their clothes are changed on purpose).

    python3 tests/test_culture_clothing.py           (check, about 80 s)
    python3 tests/test_culture_clothing.py quick     (without the live simulation, about 10 s)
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
    if "quick" not in sys.argv[1:]:
        check_live()
    print(("SOME CHECKS FAILED" if FAILS else "all culture clothing checks passed") + " in %.0fs" % (time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
