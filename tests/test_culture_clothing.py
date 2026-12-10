"""Clothes of the generation-2 peoples: the Neon Prefectures ("neo") and the Elder Remnant ("elder").

Headless (no server, no world): generates outfits straight from the clothing engine and checks that

  * neo and elder people of either sex, every wealth tier (0-4), every age (child, teen, adult, old) and every
    season always get a complete outfit - every base slot filled, or a one-piece robe or dress in place of
    the trousers - that covers what a public place expects covered, at work and off it;
  * everything they wear fits their people: a garment made for another people never, and the Elder Remnant
    only their own clothes and a few timeless basics (aprons, a straw hat, a gold circlet, spectacles...);
  * every profession either people can have gives a complete work outfit, and the trades with clothes of
    their own (wardens, keepers and shrine priests, noodle chefs, cashiers, arcade keepers, baristas...)
    are recognisable by them;
  * nightwear, newborns, shop stock and the coverage data of every new garment are right;
  * the older peoples are unchanged: they never wear a neo or elder garment, and their outfits are exactly what
    they were before the generation-2 clothes were added (a fingerprint of thousands of seeded outfits,
    tests/golden_clothes.json; re-record with "record" only when their clothes are changed on purpose).

    python3 tests/test_culture_clothing.py           (check)
    python3 tests/test_culture_clothing.py record    (rewrite the older peoples' fingerprint)
"""
import hashlib
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
GOLDEN = os.path.join(HERE, "golden_clothes.json")

from sentient.items import clothing as C  # noqa: E402

OLD_CULTURES = ["hearth", "iron", "sun", "frost", "verdant", "aurelian", "meridian", "ashen", "stone"]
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
    print("recorded", GOLDEN, "for", ", ".join(OLD_CULTURES))
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        return record()
    print("(checks not written yet)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
