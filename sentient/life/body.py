"""Physiology and the body's sensory (nervous) system.

The model is deliberately grounded in real physiology, simplified to run at
game speed:

  * blood volume ~70 ml/kg; haemorrhagic shock classes by percent lost
    (I < 15 %, II 15-30 % tachycardia, III 30-40 % hypotension/confusion,
    IV > 40 % loss of consciousness, death beyond ~50 %)
  * heart rate and systolic pressure respond to exertion, fear, pain and
    blood loss; SpO2 falls with lung injury, drowning and blood loss
  * consciousness integrates pain shock, hypoxia, blood loss, intoxication,
    sedation and head trauma
  * blood alcohol (g/dL) follows the Widmark formula and is metabolised at
    ~0.015 g/dL per hour; nausea, slurred movement and blackout thresholds
  * poisons accumulate as a toxin load that harms the liver and other organs
  * core temperature drifts with weather, clothing warmth, wetness and
    exertion: hypothermia below 35 C, hyperthermia above 39 C
  * wounds bleed by type (cut / pierce / gunshot), blunt hits may fracture
    bones, open wounds risk infection unless dressed
  * every touch, pressure, temperature or pain stimulus is delivered as a
    sensation event with body part, intensity and source so the mind can
    appraise it (who, where, in public or private)
"""
import math
import random

PARTS = {
    # name: (max hp, bleed factor, vital organ chance, nerve density, region tag, intimate)
    "head": (40, 1.2, 0.35, 0.9, "head", False),
    "neck": (25, 1.8, 0.25, 0.8, "neck", False),
    "chest": (80, 1.0, 0.30, 0.6, "chest", True),
    "abdomen": (60, 1.1, 0.30, 0.6, "abdomen", False),
    "pelvis": (60, 1.0, 0.15, 0.95, "pelvis", True),
    "back": (70, 0.8, 0.10, 0.5, "back", False),
    "l_upper_arm": (35, 0.8, 0.0, 0.5, "upper_arms", False), "r_upper_arm": (35, 0.8, 0.0, 0.5, "upper_arms", False),
    "l_forearm": (30, 0.8, 0.0, 0.6, "forearms", False), "r_forearm": (30, 0.8, 0.0, 0.6, "forearms", False),
    "l_hand": (20, 0.6, 0.0, 0.95, "hands", False), "r_hand": (20, 0.6, 0.0, 0.95, "hands", False),
    "l_thigh": (50, 1.2, 0.05, 0.6, "thighs", False), "r_thigh": (50, 1.2, 0.05, 0.6, "thighs", False),
    "l_shin": (35, 0.8, 0.0, 0.5, "shins", False), "r_shin": (35, 0.8, 0.0, 0.5, "shins", False),
    "l_foot": (20, 0.6, 0.0, 0.85, "feet", False), "r_foot": (20, 0.6, 0.0, 0.85, "feet", False),
    "buttocks": (40, 0.7, 0.0, 0.7, "buttocks", True),
}
# relative chance that a random hit lands on each part
HIT_WEIGHTS = {"head": 0.08, "neck": 0.03, "chest": 0.2, "abdomen": 0.14, "pelvis": 0.05, "back": 0.06, "l_upper_arm": 0.05,
               "r_upper_arm": 0.05, "l_forearm": 0.04, "r_forearm": 0.04, "l_hand": 0.02, "r_hand": 0.02, "l_thigh": 0.06,
               "r_thigh": 0.06, "l_shin": 0.04, "r_shin": 0.04, "l_foot": 0.01, "r_foot": 0.01, "buttocks": 0.0}
ORGANS = {"head": ["brain", "eyes"], "neck": ["trachea", "carotid"], "chest": ["heart", "lungs"],
          "abdomen": ["liver", "stomach", "intestines", "kidneys"], "pelvis": ["bladder"], "back": ["spine"]}
BONES = {"head": "skull", "chest": "ribs", "pelvis": "pelvis", "l_upper_arm": "humerus", "r_upper_arm": "humerus",
         "l_forearm": "radius", "r_forearm": "radius", "l_thigh": "femur", "r_thigh": "femur", "l_shin": "tibia", "r_shin": "tibia",
         "l_hand": "hand bones", "r_hand": "hand bones", "l_foot": "foot bones", "r_foot": "foot bones", "neck": "vertebrae",
         "back": "spine"}


class Body:
    def __init__(self, mass=70.0, height=1.75, fitness=0.5, sex="m", age=30.0, species="human"):
        self.species = species
        self.mass = mass
        self.height = height
        self.fitness = fitness
        self.sex = sex
        self.age = age
        self.parts = {k: {"hp": v[0], "max": v[0], "bleed": 0.0, "frac": False, "pain": 0.0, "dressed": False, "infect": 0.0,
                          "burn": 0.0} for k, v in PARTS.items()}
        self.organs = {o: 1.0 for lst in ORGANS.values() for o in lst}
        self.blood_max = 70.0 * mass                   # ml
        self.blood = self.blood_max
        self.hr = 62 + (1 - fitness) * 18
        self.sys_bp = 118.0
        self.spo2 = 98.0
        self.temp = 37.0
        self.shiver = 0.0
        self.cold_stress = 0.0
        self.heat_stress = 0.0
        self.consciousness = 1.0
        self.pain = 0.0
        self.nausea = 0.0
        self.bac = 0.0
        self.toxin = 0.0
        self.toxin_kind = None
        self.sedation = 0.0
        self.stimulant = 0.0
        self.adrenaline = 0.0
        self.hallucination = 0.0
        self.paralysis = 0.0
        self.breath = 1.0              # 0..1 air left when submerged
        self.stamina = 1.0
        self.energy = 1.0              # 1 rested .. 0 exhausted
        self.hunger = 0.15             # 0 sated .. 1 starving
        self.thirst = 0.15
        self.dehyd = 0.0               # damage from going without water at full thirst (1 = fatal, ~2 days)
        self.starve = 0.0              # damage from going without food at full hunger (1 = fatal, ~8 days)
        self.collapsed = False         # passed out from exhaustion (sleeps where they fell)
        # an NPC in God mode: hurt like anyone, but heals 1 point (1 % of full health) a second, never drops below 1
        # point, never faints or dies.  (`god` is different: the player's invulnerability - hits don't land at all.)
        self.immortal = False
        self.bladder = 0.1
        self.hygiene = 0.9
        self.wet = 0.0
        self.alive = True
        self.cause_of_death = None
        self.unconscious = False
        self.pregnant = None           # {"father": id, "t0": seconds, "due": seconds}
        self.effects = []              # timed effects [name, magnitude, remaining seconds]
        self.sensations = []           # pending sensation events for the mind
        self.immune = 0.6 + fitness * 0.3
        self.god = False

    # ------------------------------------------------------------------
    @property
    def blood_loss(self):
        return 1.0 - self.blood / self.blood_max

    def shock_class(self):
        l = self.blood_loss
        return 0 if l < 0.15 else 1 if l < 0.30 else 2 if l < 0.40 else 3

    def health(self):
        """0..1 overall condition for HUD meters."""
        hp = sum(p["hp"] for p in self.parts.values()) / sum(p["max"] for p in self.parts.values())
        return max(0.0, min(1.0, hp * 0.6 + (1 - self.blood_loss * 2) * 0.4)) if self.alive else 0.0

    def total_bleed(self):
        return sum(p["bleed"] for p in self.parts.values())

    def mobility(self):
        """Movement multiplier from leg injuries, pain, intoxication and exhaustion."""
        legs = 1.0
        for side in ("l", "r"):
            for part in ("thigh", "shin", "foot"):
                p = self.parts["%s_%s" % (side, part)]
                if p["frac"]:
                    legs -= 0.3
                legs -= (1 - p["hp"] / p["max"]) * 0.15
        m = legs * (1 - self.pain * 0.4) * (1 - min(0.6, self.bac * 1.5)) * (0.55 + 0.45 * self.stamina) * (1 - self.paralysis)
        if self.consciousness < 0.5:
            m *= 0.2
        return max(0.0, min(1.25, m * (1 + self.stimulant * 0.15)))

    def dexterity(self):
        hands = 1.0
        for side in ("l", "r"):
            for part in ("hand", "forearm"):
                p = self.parts["%s_%s" % (side, part)]
                if p["frac"]:
                    hands -= 0.25
        return max(0.1, hands * (1 - self.pain * 0.3) * (1 - min(0.7, self.bac * 2)))

    # ------------------------------------------------------------------
    def sense(self, part, kind, intensity, source=None, data=None):
        """Deliver a stimulus to the nervous system (touch, pressure, pain, heat, cold, tickle, caress, grab, impact)."""
        dens = PARTS.get(part, (0, 0, 0, 0.5, "", False))[3]
        felt = intensity * dens * max(0.1, self.consciousness)
        if kind == "pain":
            felt *= (1 - self.sedation * 0.7) * (1 - self.adrenaline * 0.4)
        ev = {"part": part, "region": PARTS.get(part, (0, 0, 0, 0, part, False))[4], "kind": kind, "intensity": round(felt, 3),
              "source": source, "intimate": PARTS.get(part, (0, 0, 0, 0, "", False))[5], "data": data or {}}
        self.sensations.append(ev)
        if len(self.sensations) > 40:
            self.sensations = self.sensations[-40:]
        return ev

    def bleeding(self):
        """Total open bleeding (ml per second)."""
        return sum(p["bleed"] for p in self.parts.values() if not p["dressed"]) + \
            sum(p["bleed"] * 0.3 for p in self.parts.values() if p["dressed"])

    def hit(self, part=None, dmg=10.0, dtype="blunt", source=None, rng=None, armor=0.0):
        """Apply an injury.  Returns a list of event strings."""
        rng = rng or random
        if not self.alive:
            return []
        if self.god:
            self.sense(part or "chest", "impact", min(1.0, dmg / 30.0), source)
            return ["shrug"]
        if part is None:
            r = rng.random() * sum(HIT_WEIGHTS.values())
            for k, w in HIT_WEIGHTS.items():
                r -= w
                if r <= 0:
                    part = k
                    break
            part = part or "chest"
        p = self.parts[part]
        mult = {"blunt": 1.0, "cut": 1.0, "pierce": 1.1, "firearm": 1.35, "fall": 1.0, "burn": 0.8, "bite": 1.0}.get(dtype, 1.0)
        dmg = max(0.0, dmg * mult * (1 - armor))
        p["hp"] = max(0.0, p["hp"] - dmg)
        ev = []
        frac = PARTS[part]
        if dtype in ("cut", "pierce", "firearm", "bite"):
            bleed = dmg * frac[1] * {"cut": 1.3, "pierce": 1.0, "firearm": 1.6, "bite": 0.9}[dtype] * 0.9
            p["bleed"] += bleed
            p["dressed"] = False
            ev.append("bleeding")
        if dtype in ("blunt", "fall") and BONES.get(part) and dmg > p["max"] * 0.35 and rng.random() < 0.55:
            if not p["frac"]:
                p["frac"] = True
                ev.append("fracture:" + BONES[part])
        if dtype == "burn":
            p["burn"] = min(1.0, p["burn"] + dmg / p["max"])
        # organ damage
        organs = ORGANS.get(part, [])
        if organs and rng.random() < frac[2] * min(1.0, dmg / 15.0) * (1.6 if dtype in ("pierce", "firearm") else 0.7):
            o = rng.choice(organs)
            self.organs[o] = max(0.0, self.organs[o] - min(1.0, dmg / 40.0))
            ev.append("organ:" + o)
            if o in ("carotid",):
                p["bleed"] += 25.0
            if o == "lungs":
                self.spo2 -= 6
        p["pain"] = min(1.0, p["pain"] + dmg / p["max"] * 0.9 + (0.3 if p["frac"] else 0))
        self.adrenaline = min(1.0, self.adrenaline + 0.25)
        self.sense(part, "pain", min(1.0, dmg / 20.0), source, {"dtype": dtype})
        if part == "head" and dmg > 12 and rng.random() < 0.45 and not self.immortal:
            self.consciousness = min(self.consciousness, 0.25)
            ev.append("knockout")
        if self.immortal:
            self._immortal_floor()
        self._check_death()
        if not self.alive:
            ev.append("death")
        return ev

    def _immortal_floor(self):
        """Hurt, but never below 1 point and never out cold: no part or organ is destroyed, blood never runs low
        enough to black out."""
        for p in self.parts.values():
            p["hp"] = max(p["hp"], min(1.0, p["max"]))            # never below 1 point
        for o in self.organs:
            self.organs[o] = max(self.organs[o], 0.05)
        self.blood = max(self.blood, self.blood_max * 0.72)
        self.spo2 = max(self.spo2, 90.0)
        self.temp = min(max(self.temp, 34.5), 40.0)
        self.consciousness = max(self.consciousness, 0.6)
        self.unconscious = False
        self.collapsed = False
        self.dehyd = min(self.dehyd, 0.3)
        self.starve = min(self.starve, 0.5)

    def _immortal_tick(self, dt):
        """Regenerate 1 point a second (every wound, as the F6 inspector counts them): wounds close, blood and organs
        recover at a matching pace."""
        k = 0.01 * dt
        for p in self.parts.values():
            p["hp"] = min(p["max"], p["hp"] + 1.0 * dt)
            p["bleed"] = max(0.0, p["bleed"] * (1.0 - min(1.0, k * 20.0)) - k * 2.0)
            p["pain"] = max(0.0, p["pain"] - k * 2.0)
            if p["frac"] and p["hp"] >= p["max"] * 0.8:
                p["frac"] = False
        for o in self.organs:
            self.organs[o] = min(1.0, self.organs[o] + k)
        self.blood = min(self.blood_max, self.blood + self.blood_max * k)
        self._immortal_floor()

    def _check_death(self):
        if self.god or self.immortal or not self.alive:
            return
        cause = None
        if self.parts["head"]["hp"] <= 0 or self.organs["brain"] <= 0.05:
            cause = "head trauma"
        elif self.organs["heart"] <= 0.05:
            cause = "cardiac trauma"
        elif self.blood_loss > 0.5:
            cause = "blood loss"
        elif self.spo2 < 50:
            cause = "hypoxia"
        elif self.temp < 28.0:
            cause = "hypothermia"
        elif self.temp > 43.0:
            cause = "hyperthermia"
        elif self.toxin > 1.0:
            cause = "poisoning"
        elif self.starve >= 1.0:
            cause = "starvation"
        elif self.dehyd >= 1.0:
            cause = "dehydration"
        elif self.bac > 0.45:
            cause = "alcohol poisoning"
        if cause:
            self.alive = False
            self.cause_of_death = cause
            self.consciousness = 0.0

    # ------------------------------------------------------------------
    def consume(self, food=None, potion=None, rng=None):
        rng = rng or random
        out = []
        if food:
            self.hunger = max(0.0, self.hunger - food.get("nutrition", 0) * 0.035)
            self.thirst = max(0.0, self.thirst - food.get("hydration", 0) * 0.025)
            alc = food.get("alcohol", 0)
            if alc:
                # Widmark: grams of alcohol / (body water * mass) ; a serving is ~330 ml
                grams = 330.0 * alc * 0.789
                r = 0.68 if self.sex == "m" else 0.55
                self.bac += grams / (r * self.mass * 1000.0) * 100.0
                out.append("drink")
            if food.get("poison"):
                if rng.random() < food["poison"]:
                    self.toxin += food["poison"] * 0.25
                    self.nausea = min(1.0, self.nausea + food["poison"] * 0.8)
                    self.toxin_kind = self.toxin_kind or "food poisoning"
                    out.append("sick")
            if food.get("nausea"):
                self.nausea = min(1.0, self.nausea + food["nausea"])
            if food.get("stimulant"):
                self.effects.append(["stimulant", food["stimulant"], 400.0])
            if food.get("calm"):
                self.effects.append(["calm", food["calm"], 300.0])
            if food.get("hallucinogen"):
                self.effects.append(["hallucinogen", food["hallucinogen"], 300.0])
        if potion:
            for (name, mag, dur) in potion.get("effects", []):
                if name == "heal":
                    self.heal(mag)
                elif name == "heal_part":
                    worst = min(self.parts.values(), key=lambda q: q["hp"] / q["max"])
                    worst["hp"] = min(worst["max"], worst["hp"] + mag)
                elif name == "stop_bleeding":
                    for prt in sorted(self.parts.values(), key=lambda q: -q["bleed"]):
                        if prt["bleed"] > 0:
                            prt["bleed"] *= (1 - mag)
                            prt["dressed"] = True
                            break
                elif name == "set_fracture":
                    for prt in self.parts.values():
                        if prt["frac"]:
                            prt["frac"] = False
                            prt["pain"] *= 0.5
                            break
                elif name == "cure_poison":
                    self.toxin = 0.0
                    self.toxin_kind = None
                elif name == "poison":
                    self.toxin += mag
                    self.toxin_kind = "poison"
                elif name == "wake":
                    self.consciousness = max(self.consciousness, 0.8)
                    self.sedation = 0.0
                elif name == "purge":
                    self.toxin *= 0.5
                    self.bac *= 0.7
                elif name == "nausea":
                    self.nausea = min(1.0, self.nausea + mag)
                else:
                    self.effects.append([name, mag, float(dur or 60.0)])
                out.append(name)
        return out

    def heal(self, amount):
        for p in sorted(self.parts.values(), key=lambda q: q["hp"] / q["max"]):
            add = min(amount, p["max"] - p["hp"])
            p["hp"] += add
            amount -= add
            if amount <= 0:
                break

    def full_heal(self):
        for p in self.parts.values():
            p.update({"hp": p["max"], "bleed": 0.0, "frac": False, "pain": 0.0, "infect": 0.0, "burn": 0.0})
        for o in self.organs:
            self.organs[o] = 1.0
        self.blood = self.blood_max
        self.toxin = 0.0
        self.bac = 0.0
        self.temp = 37.0
        self.spo2 = 98.0
        self.consciousness = 1.0
        self.alive = True
        self.cause_of_death = None

    # ------------------------------------------------------------------
    def tick(self, dt, env=None, game_hours=None):
        """Advance physiology by dt real seconds.  env: dict(temp_c, wet, exertion, submerged, sheltered, warmth, near_fire)."""
        if not self.alive:
            return []
        env = env or {}
        gh = game_hours if game_hours is not None else dt / 50.0  # 20 min day => 50 s per game hour
        ev = []
        # timed effects
        stim = sed = calm = hall = par = 0.0
        keep = []
        for e in self.effects:
            e[2] -= dt
            if e[2] > 0:
                keep.append(e)
                if e[0] in ("stimulant", "stamina"):
                    stim = max(stim, e[1])
                elif e[0] == "sedation":
                    sed = max(sed, e[1])
                elif e[0] == "calm":
                    calm = max(calm, e[1])
                elif e[0] == "hallucinogen":
                    hall = max(hall, e[1])
                elif e[0] == "paralysis":
                    par = max(par, e[1])
                elif e[0] == "pain":
                    pass
        self.effects = keep
        self.stimulant, self.sedation, self.hallucination, self.paralysis = stim, sed, hall, par
        # bleeding (ml per real second scaled to game time: wounds are urgent but survivable with care)
        bleed = 0.0
        for p in self.parts.values():
            if p["bleed"] > 0:
                # small wounds clot within a minute or two; binding them stops them much sooner
                clot = 0.012 if not p["dressed"] else 0.06
                p["bleed"] = max(0.0, p["bleed"] * (1 - clot * dt) - 0.05 * dt)
                bleed += p["bleed"]
                if not p["dressed"] and p["hp"] < p["max"]:
                    p["infect"] = min(1.0, p["infect"] + 0.00002 * dt * (1 - self.immune) * (1.5 - self.hygiene))
        if bleed > 0:
            self.blood = max(0.0, self.blood - bleed * dt)
        elif self.blood < self.blood_max:
            self.blood = min(self.blood_max, self.blood + self.blood_max * 0.02 * gh)
        # pain
        raw = sum(p["pain"] for p in self.parts.values()) / 3.0 + sum(0.15 for p in self.parts.values() if p["frac"])
        raw += max(0.0, self.temp - 39.5) * 0.15 + max(0.0, 35.0 - self.temp) * 0.1
        self.pain = max(0.0, min(1.0, raw * (1 - sed * 0.7) * (1 - self.adrenaline * 0.35)))
        for p in self.parts.values():
            if not p["frac"]:
                p["pain"] = max(0.0, p["pain"] - 0.002 * dt)
            if p["hp"] < p["max"] and p["bleed"] < 0.1:
                p["hp"] = min(p["max"], p["hp"] + p["max"] * 0.03 * gh * (0.5 + self.immune) * (0.3 if p["frac"] else 1.0))
            if p["infect"] > 0.5:
                self.temp = min(41.0, self.temp + 0.002 * dt)
        # circulation
        exertion = env.get("exertion", 0.0)
        target_hr = 62 + (1 - self.fitness) * 18 + exertion * 90 + self.adrenaline * 60 + self.pain * 25 + self.blood_loss * 160 \
            + stim * 25 - sed * 15 + self.bac * 40
        self.hr += (target_hr - self.hr) * min(1.0, dt * 0.5)
        target_bp = 118 - max(0.0, self.blood_loss - 0.15) * 260 - sed * 15 + self.adrenaline * 15
        self.sys_bp += (target_bp - self.sys_bp) * min(1.0, dt * 0.4)
        # respiration and oxygen
        lungs = self.organs["lungs"]
        target_spo2 = 98 - (1 - lungs) * 30 - max(0.0, self.blood_loss - 0.3) * 60
        if env.get("submerged"):
            self.breath = max(0.0, self.breath - dt / (25.0 + self.fitness * 20))
            if self.breath <= 0:
                target_spo2 = 30
        else:
            self.breath = min(1.0, self.breath + dt * 0.3)
        self.spo2 += (target_spo2 - self.spo2) * min(1.0, dt * (0.3 if target_spo2 < self.spo2 else 0.15))
        # temperature: a heat balance in watts on the body's heat capacity (~245 kJ per degree), run on
        # game hours. The body defends its core first - narrowing skin vessels (cuts heat loss by up to
        # 40%), then shivering (up to 300 W, tiring), sweating when hot - so people feel cold long before
        # the core cools; only when those defences are overwhelmed (wet, windy, freezing, exhausted)
        # does the core temperature fall. cold_stress / heat_stress (0..1) are what the mind feels.
        amb = env.get("temp_c", 18.0)
        warmth = env.get("warmth", 0.5) + (1.4 if env.get("blanket") else 0.0)
        if env.get("near_fire"):
            amb += 15
        if env.get("sheltered"):
            amb = amb * 0.5 + 18 * 0.5
        wet = max(self.wet, env.get("wet", 0.0))
        # outfit warmth is ~1 for summer clothes, ~1.8 for winter wear (0 = nothing on)
        k = 24.0 / (1.0 + 2.0 * max(0.0, warmth)) * (1 + wet * 1.5)
        loss = (34.0 - amb) * k                                   # negative when the air is hotter than skin
        base = 80.0 + exertion * 600.0 + self.adrenaline * 60.0
        vaso = shiver = sweat = 0.0
        if loss > base:
            vaso = min(0.4, (loss - base) / max(1.0, loss))
            loss *= 1.0 - vaso
            cap = 300.0 * (0.4 + 0.6 * self.energy) * (1 - sed * 0.5)
            shiver = min(1.0, max(0.0, loss - base) / max(1.0, cap))
            prod = base + shiver * cap
        else:
            prod = base
            sweat = min(1.0, max(0.0, base - loss) / 600.0) if base - loss > 40.0 else 0.0
            loss += sweat * 600.0 * (0.5 if env.get("humid") else 1.0)
        self.energy = max(0.0, self.energy - shiver * 0.05 * gh)
        # balanced: the core settles near its set point (a touch low while shivering, high while sweating);
        # unbalanced: it drifts by the leftover heat
        setp = 37.0 - shiver * 0.4 + sweat * 0.5
        net = prod - loss
        self.temp += net * 0.0147 * gh
        if abs(net) < 15.0:
            self.temp += (setp - self.temp) * min(1.0, 2.0 * gh)
        self.temp = max(20.0, min(44.0, self.temp))
        self.shiver = shiver
        self.cold_stress = min(1.0, vaso * 1.2 + shiver * 0.7 + max(0.0, 36.0 - self.temp) * 0.5)
        self.heat_stress = min(1.0, sweat * 0.8 + max(0.0, self.temp - 37.8) * 0.6)
        self.wet = max(0.0, wet - dt * (0.01 if not env.get("raining") else -0.02))
        self.wet = min(1.0, self.wet)
        # alcohol and toxins
        if self.bac > 0:
            self.bac = max(0.0, self.bac - 0.015 * gh)
            if self.bac > 0.12:
                self.nausea = min(1.0, self.nausea + (self.bac - 0.12) * 0.01 * dt)
        if self.toxin > 0:
            self.organs["liver"] = max(0.0, self.organs["liver"] - self.toxin * 0.0004 * dt)
            self.nausea = min(1.0, self.nausea + self.toxin * 0.003 * dt)
            self.toxin = max(0.0, self.toxin - 0.02 * gh * self.organs["liver"])
        self.nausea = max(0.0, self.nausea - 0.004 * dt)
        if self.nausea > 0.85 and random.random() < 0.02 * dt:
            ev.append("vomit")
            self.nausea *= 0.4
            self.toxin *= 0.8
            self.hunger = min(1.0, self.hunger + 0.15)
        # needs (per game hour). Full hunger or thirst is a warning, not a death sentence: harm builds up
        # while it lasts (about two days without water, a week or more without food) and heals once fed.
        self.hunger = min(1.0, self.hunger + 0.028 * gh * (1 + exertion))
        self.thirst = min(1.0, self.thirst + 0.04 * gh * (1 + exertion + max(0.0, amb - 28) * 0.05))
        if self.thirst >= 0.999:
            self.dehyd = min(1.0, self.dehyd + gh / 40.0)
        else:
            self.dehyd = max(0.0, self.dehyd - gh / 12.0)
        if self.hunger >= 0.999:
            self.starve = min(1.0, self.starve + gh / 200.0)
        else:
            self.starve = max(0.0, self.starve - gh / 60.0)
        if self.collapsed:
            # passed out: the body rests where it lies until there is a little strength again
            self.energy = min(1.0, self.energy + 0.14 * gh)
            if self.energy >= 0.3:
                self.collapsed = False
        else:
            self.energy = max(0.0, self.energy - 0.045 * gh * (1 + exertion * 0.8) * (1 - stim * 0.6))
            if self.energy <= 0.0:
                self.collapsed = True
        self.bladder = min(1.0, self.bladder + 0.06 * gh)
        self.hygiene = max(0.0, self.hygiene - 0.012 * gh * (1 + exertion))
        self.stamina = max(0.0, min(1.0, self.stamina + (-exertion * 0.25 + (1 - exertion) * 0.12 * (0.5 + self.fitness)) * dt))
        self.adrenaline = max(0.0, self.adrenaline - 0.02 * dt)
        # consciousness
        c = 1.0
        if self.pain > 0.85:
            c -= (self.pain - 0.85) * 4
        c -= max(0.0, self.blood_loss - 0.3) * 6
        c -= max(0.0, 88 - self.spo2) * 0.04
        c -= max(0.0, self.bac - 0.25) * 4
        c -= sed * 0.8
        c -= max(0.0, 33 - self.temp) * 0.2
        if self.energy <= 0.02:
            c -= 0.6
        if self.collapsed:
            c -= 0.8
        c -= max(0.0, self.dehyd - 0.3) * 0.8 + max(0.0, self.starve - 0.5) * 0.6
        c = max(0.0, min(1.0, c))
        if c < self.consciousness:
            self.consciousness = c
        else:
            self.consciousness = min(c, self.consciousness + dt * 0.05)
        if self.immortal:
            self._immortal_tick(dt)
        was = self.unconscious
        self.unconscious = self.consciousness < 0.25
        if self.unconscious and not was:
            ev.append("faint")
        if was and not self.unconscious:
            ev.append("wake")
        # pregnancy
        if self.pregnant:
            ev += self._pregnancy_tick()
        self._check_death()
        if not self.alive:
            ev.append("death")
        return ev

    def _pregnancy_tick(self):
        return []

    # ------------------------------------------------------------------
    def vitals(self):
        return {"hr": round(self.hr), "bp": round(self.sys_bp), "spo2": round(self.spo2, 1), "temp": round(self.temp, 1),
                "blood": round(self.blood), "blood_max": round(self.blood_max), "shock": self.shock_class(),
                "pain": round(self.pain, 2), "nausea": round(self.nausea, 2), "bac": round(self.bac, 3),
                "toxin": round(self.toxin, 2), "conscious": round(self.consciousness, 2), "stamina": round(self.stamina, 2),
                "energy": round(self.energy, 2), "hunger": round(self.hunger, 2), "thirst": round(self.thirst, 2),
                "bladder": round(self.bladder, 2), "hygiene": round(self.hygiene, 2), "alive": self.alive,
                "cause": self.cause_of_death, "bleed": round(self.total_bleed(), 2), "breath": round(self.breath, 2),
                "wounds": {k: {"hp": round(p["hp"], 1), "max": p["max"], "bleed": round(p["bleed"], 2), "frac": p["frac"],
                               "dressed": p["dressed"], "infect": round(p["infect"], 2)}
                           for k, p in self.parts.items() if p["hp"] < p["max"] or p["bleed"] > 0 or p["frac"]},
                "organs": {k: round(v, 2) for k, v in self.organs.items() if v < 1.0},
                "pregnant": bool(self.pregnant), "god": self.god}

    def to_json(self):
        d = {k: getattr(self, k) for k in ("species", "mass", "height", "fitness", "sex", "age", "blood_max", "blood", "hr", "sys_bp",
                                           "spo2", "temp", "consciousness", "pain", "nausea", "bac", "toxin", "toxin_kind", "sedation",
                                           "stimulant", "adrenaline", "stamina", "energy", "hunger", "thirst", "bladder", "hygiene",
                                           "wet", "alive", "cause_of_death", "pregnant", "effects", "immune", "god", "breath",
                                           "dehyd", "starve", "collapsed", "immortal")}
        d["parts"] = self.parts
        d["organs"] = self.organs
        return d

    @classmethod
    def from_json(cls, d):
        b = cls(d.get("mass", 70), d.get("height", 1.75), d.get("fitness", 0.5), d.get("sex", "m"), d.get("age", 30), d.get("species", "human"))
        for k, v in d.items():
            if k in ("parts", "organs"):
                continue
            setattr(b, k, v)
        if "parts" in d:
            for k, v in d["parts"].items():
                if k in b.parts:
                    b.parts[k].update(v)
        if "organs" in d:
            b.organs.update(d["organs"])
        return b
