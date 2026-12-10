"""Combat: skills, weapons, body-part hits, armour from clothing, bleeding, pain, morale.

attack() resolves one swing / shot / throw between any two combatants
(player, NPC, creature).  Damage goes through Body.hit so every wound has a
place, a type and consequences (bleeding, fractures, organ damage, knockouts,
death).  Firearms are loud and everyone nearby hears them.
"""
import math
import random

from ..items import items as I
from ..items import clothing as C
from ..ai.perception import raycast_visibility

ARMOR = {
    # garment template -> {region: protection 0..1}
    "chainmail": {"chest": 0.55, "abdomen": 0.5, "back": 0.5, "upper_arms": 0.45},
    "helmet": {"head": 0.6},
    "leather_jacket": {"chest": 0.15, "abdomen": 0.12, "back": 0.15, "upper_arms": 0.12, "forearms": 0.12},
    "leather_vest": {"chest": 0.12, "back": 0.12, "abdomen": 0.1},
    "guard_tabard": {"chest": 0.08, "abdomen": 0.08},
    "fur_cloak": {"back": 0.15, "upper_arms": 0.08},
    "combat_boots": {"feet": 0.3, "shins": 0.15},
    "work_boots": {"feet": 0.2},
    "hard_hat": {"head": 0.35},
    "wool_coat": {"chest": 0.08, "back": 0.08, "upper_arms": 0.05},
    "trench_coat": {"chest": 0.06, "back": 0.06},
    # generation 2: the Elder Remnant's wardens wear scale and a crested helm; the Prefectures' padded and work wear
    "warden_scale_coat": {"chest": 0.5, "abdomen": 0.45, "back": 0.45, "upper_arms": 0.35, "pelvis": 0.2, "thighs": 0.15},
    "warden_helm": {"head": 0.55},
    "warden_tabard": {"chest": 0.08, "abdomen": 0.08},
    "mountain_boots": {"feet": 0.25, "shins": 0.12},
    "jika_tabi": {"feet": 0.1},
    "puffer_jacket": {"chest": 0.08, "back": 0.08, "upper_arms": 0.06},
    "patrol_jacket": {"chest": 0.06, "back": 0.06},
}
PART_REGION = {"head": "head", "neck": "neck", "chest": "chest", "abdomen": "abdomen", "pelvis": "pelvis", "back": "back",
               "l_upper_arm": "upper_arms", "r_upper_arm": "upper_arms", "l_forearm": "forearms", "r_forearm": "forearms",
               "l_hand": "hands", "r_hand": "hands", "l_thigh": "thighs", "r_thigh": "thighs", "l_shin": "shins", "r_shin": "shins",
               "l_foot": "feet", "r_foot": "feet", "buttocks": "buttocks"}


def armor_for(outfit, part):
    region = PART_REGION.get(part, part)
    prot = 0.0
    for inst in (outfit or {}).values():
        key = inst.get("k", "").split(":", 1)[-1]
        a = ARMOR.get(key)
        if a and region in a:
            prot = max(prot, a[region] * (1.0 - 0.12 * (int(inst.get("q", 1)) - 1)))
    return prot


def weapon_of(held):
    if not held:
        return {"dmg": 2.0, "type": "blunt", "skill": "unarmed", "reach": 2.0, "speed": 1.4}, None
    d = I.get(held["k"]) if isinstance(held, dict) else I.get(held)
    if d and d.get("weapon"):
        return d["weapon"], d
    if d and d["cat"] == "block":
        return {"dmg": 2.5, "type": "blunt", "skill": "melee", "reach": 2.2, "speed": 1.0}, d
    return {"dmg": 2.0, "type": "blunt", "skill": "unarmed", "reach": 2.0, "speed": 1.4}, d


def resolve(attacker, target, rng=None, aim_part=None, distance=1.5, world=None, eye=None, target_pos=None, darkness=0.0):
    """attacker/target: dicts with skills, stats, body, outfit, held, crouch, defending.  Returns result dict."""
    rng = rng or random
    w, d = weapon_of(attacker.get("held"))
    skill = attacker.get("skills", {}).get(w["skill"], 0.2)
    st = attacker.get("stats", {})
    ts = target.get("stats", {})
    ranged = w["type"] == "firearm" or w["skill"] == "bow"
    if not ranged and distance > w.get("reach", 2.5) + 0.4:
        return {"hit": False, "why": "out of reach", "cooldown": 0.25}
    chance = 0.5 + skill * 0.35 + st.get("agility", 0.5) * 0.1 - ts.get("agility", 0.5) * (0.18 if not ranged else 0.05)
    chance -= darkness * 0.25
    if ranged:
        chance -= max(0.0, distance - 8) * 0.012 * (1.2 - skill)
        if world is not None and eye is not None and target_pos is not None:
            vis = raycast_visibility(world, eye, (target_pos[0], target_pos[1] + 1.2, target_pos[2]))
            if vis <= 0.05:
                return {"hit": False, "why": "no line of fire", "cooldown": 1.0 / max(0.1, w.get("speed", 1.0)), "noise": w.get("noise", 0)}
            chance *= 0.5 + 0.5 * vis
    if target.get("unconscious") or target.get("asleep"):
        chance = 0.98
    if target.get("defending") and not ranged:
        chance -= 0.15 + ts.get("agility", 0.5) * 0.1
    chance = max(0.05, min(0.97, chance))
    cooldown = 1.0 / max(0.15, w.get("speed", 1.0)) * (1.15 - st.get("agility", 0.5) * 0.3)
    res = {"cooldown": cooldown, "noise": w.get("noise", 0.0), "weapon": d["name"] if d else "fists", "wtype": w["type"]}
    if rng.random() > chance:
        res.update({"hit": False, "why": "missed"})
        return res
    part = aim_part
    if part is None or rng.random() > 0.35 + skill * 0.5:
        part = None
    dmg = w["dmg"] * attacker.get("dmg_scale", 1.0)        # a rat's bite is not a bear's
    if attacker.get("parts"):
        part = rng.choice(attacker["parts"])                  # small things only reach legs and feet
    if not ranged:
        dmg *= 0.65 + st.get("strength", 0.5) * 0.7
    dmg *= rng.uniform(0.8, 1.2) * (1.0 + skill * 0.25)
    if w.get("pellets"):
        dmg *= max(0.25, 1.0 - distance / 22.0)
    body = target["body"]
    if part is None:
        from ..life.body import HIT_WEIGHTS
        r = rng.random() * sum(HIT_WEIGHTS.values())
        for k, wt in HIT_WEIGHTS.items():
            r -= wt
            if r <= 0:
                part = k
                break
        part = part or "chest"
    arm = armor_for(target.get("outfit"), part)
    if w["type"] == "firearm":
        arm *= 0.5
    ev = body.hit(part, dmg, w["type"] if w["type"] != "firearm" else "firearm", attacker.get("id"), rng, armor=arm)
    res.update({"hit": True, "part": part, "dmg": round(dmg * (1 - arm), 1), "events": ev, "armor": round(arm, 2)})
    return res


def describe(res, a_name, t_name):
    if not res.get("hit"):
        return "%s %s %s." % (a_name, "misses" if res.get("why") == "missed" else "can't reach", t_name)
    part = res["part"].replace("l_", "left ").replace("r_", "right ").replace("_", " ")
    ev = res.get("events", [])
    extra = ""
    if any(e.startswith("fracture") for e in ev):
        extra = " Bone cracks!"
    if "death" in ev:
        extra += " %s collapses, lifeless." % t_name
    elif "knockout" in ev:
        extra += " %s is knocked out cold." % t_name
    elif "bleeding" in ev:
        extra += " Blood flows."
    return "%s hits %s in the %s with %s (%s).%s" % (a_name, t_name, part, res.get("weapon", "a weapon"), res.get("dmg"), extra)
