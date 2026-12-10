"""Background simulation of off-screen towns (runs in worker processes).

A job carries compact summaries of every NPC of one town who is not near the
player, the town's stock and treasury, and the time that has passed.  The
worker replays the elapsed game hours: each person follows their schedule
(sleep, work, meals, leisure), earns and spends money, produces and consumes
the town's goods, builders advance construction, people who share a place
talk and grow closer or apart, couples marry, consenting adult partners may
conceive (births nine months later), everyone ages (respecting the ageing
toggle), some die, and those who long to see the player travel toward them.
The result is a set of field updates plus events the main process applies.
"""
import math
import random
import time

WAGE = {"laborer": 0.8, "farmer": 0.9, "builder": 1.0, "miner": 1.1, "lumberjack": 0.9, "fisher": 0.9, "hunter": 1.0, "shepherd": 0.8,
        "baker": 1.2, "butcher": 1.2, "blacksmith": 1.6, "carpenter": 1.4, "weaver": 1.1, "tailor": 1.3, "tanner": 1.1, "potter": 1.1,
        "glassblower": 1.5, "brewer": 1.4, "alchemist": 1.8, "jeweler": 2.4, "printer": 1.6, "scribe": 1.3, "cheesemaker": 1.2,
        "chandler": 1.1, "beekeeper": 1.0, "dyer": 1.1, "miller": 1.2, "mason": 1.4, "gunsmith": 2.2, "tinkerer": 1.8, "fishmonger": 1.1,
        "grocer": 1.1, "barkeep": 1.3, "cook": 1.2, "pawnbroker": 1.7, "banker": 4.0, "stockbroker": 4.5, "doctor": 3.0, "priest": 1.0,
        "librarian": 1.1, "merchant": 1.8, "clothier": 1.6, "barber": 1.1, "animal_trainer": 1.2, "armorer": 1.7, "fletcher": 1.2,
        "guard": 1.4, "soldier": 1.4, "noble": 8.0, "musician": 1.0, "teacher": 1.2, "florist": 1.1, "executive": 12.0, "clerk": 1.5,
        "barista": 1.1, "explorer": 1.3, "noodle_chef": 1.2, "arcade_keeper": 1.1, "curator": 1.5, "cashier": 1.0}
PRODUCES = {"farmer": "food", "fisher": "food", "hunter": "food", "baker": "food", "butcher": "food", "cheesemaker": "food",
            "shepherd": "cloth", "lumberjack": "wood", "carpenter": "goods", "miner": "ore", "mason": "stone", "blacksmith": "goods",
            "weaver": "cloth", "tailor": "cloth", "tanner": "cloth", "potter": "goods", "glassblower": "goods", "brewer": "food",
            "jeweler": "luxury", "gunsmith": "goods", "tinkerer": "goods", "chandler": "fuel", "beekeeper": "food", "miller": "food",
            "builder": "stone", "barista": "food", "noodle_chef": "food", "cashier": "goods", "curator": "luxury"}


def _h01(*args):
    h = 1469598103934665603
    for a in args:
        for c in str(a):
            h ^= ord(c)
            h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
        h ^= 0x2F
    return (h & 0xFFFFFFFF) / 4294967296.0


def _pair_attraction(a, b):
    """Stand-in for visual attraction while both are off-screen: stable per pair, respects orientation and age."""
    if a["age"] < 18 or b["age"] < 18:
        return 0.0
    oa, ob = a.get("orient", "hetero"), b.get("orient", "hetero")
    same = a["sex"] == b["sex"]
    if (oa == "hetero" and same) or (oa == "homo" and not same) or (ob == "hetero" and same) or (ob == "homo" and not same):
        return 0.0
    gap = abs(a["age"] - b["age"])
    return max(0.0, _h01(min(a["id"], b["id"]), max(a["id"], b["id"]), "att") * 0.75 + 0.15 - gap / 60.0)


def _location(n, hour, rng):
    sch = n.get("sched") or {"wake": 6.5, "bed": 22.0, "work": [8.0, 17.0]}
    wake, bed = sch.get("wake", 6.5), sch.get("bed", 22.0)
    ws, we = sch.get("work", [8.0, 17.0])
    needs = n["needs"]
    if hour >= bed % 24 or hour < wake:
        return "home"
    if n.get("prof") and n["age"] >= 16 and ws <= hour < we and n.get("job"):
        return "work"
    if needs["hunger"] > 0.6 and rng.random() < 0.5:
        return "market"
    if 18 <= hour < bed and (n["tags"].get("outgoing", 0) + n["tags"].get("impulsive", 0) * 0.5) * rng.random() > 0.25 and n["age"] >= 16:
        return "tavern"
    if n["tags"].get("pious", 0) > 0.5 and rng.random() < 0.15:
        return "temple"
    return "home" if rng.random() < 0.6 else "street"


def simulate_town(job):
    t_start = time.time()
    rng = random.Random(job["seed"])
    dt = min(float(job["dt"]), 1200.0 * 2)  # at most two game days per job
    hours = dt / 50.0
    steps = max(1, min(48, int(round(hours))))
    hstep = hours / steps
    npcs = {n["id"]: n for n in job["npcs"]}
    upd = {nid: {} for nid in npcs}
    events = []
    stock = {"food": 0.0, "wood": 0.0, "stone": 0.0, "ore": 0.0, "cloth": 0.0, "goods": 0.0, "luxury": 0.0, "fuel": 0.0}
    treasury = 0.0
    dev = 0.0
    build = 0
    year_s = job["year_s"]
    month_s = job["month_s"]
    now = job["t"]
    hour0 = job["hour"]
    # ---- per-person life over the elapsed hours
    stores = {s["key"]: s for s in job.get("stores", [])}
    taverns = [s["key"] for s in stores.values() if s.get("store") == "tavern"]
    markets = [s["key"] for s in stores.values() if s.get("store") in ("general_store", "bakery", "greengrocer", "butchery", "eatery",
                                                                       "market_hall")]
    buckets_all = []
    for step in range(steps):
        hour = (hour0 - hours + (step + 0.5) * hstep) % 24
        buckets = {}
        for nid, n in npcs.items():
            if not n.get("alive", True):
                continue
            loc = _location(n, hour, rng)
            needs = n["needs"]
            needs["hunger"] = min(1.0, needs["hunger"] + 0.028 * hstep)
            needs["thirst"] = min(1.0, needs["thirst"] + 0.035 * hstep)
            needs["social"] = max(0.0, needs["social"] - 0.03 * hstep)
            needs["fun"] = max(0.0, needs["fun"] - 0.025 * hstep)
            needs["affection"] = max(0.0, needs["affection"] - 0.015 * hstep)
            key = None
            if loc == "home":
                key = n.get("home")
                if hour >= 22 or hour < 6:
                    needs["energy"] = min(1.0, needs["energy"] + 0.1 * hstep)
                else:
                    needs["energy"] = max(0.0, needs["energy"] - 0.03 * hstep)
                if needs["hunger"] > 0.35:
                    cost = 0.6 + rng.random() * 0.8
                    if n["wallet"] >= cost:
                        n["wallet"] -= cost
                        treasury += cost * 0.05
                    needs["hunger"] = max(0.0, needs["hunger"] - 0.45)
                    stock["food"] -= 0.15
                needs["thirst"] = max(0.0, needs["thirst"] - 0.5)
            elif loc == "work":
                key = n.get("job")
                needs["energy"] = max(0.0, needs["energy"] - 0.05 * hstep)
                needs["purpose"] = min(1.0, needs.get("purpose", 0.5) + 0.08 * hstep)
                diligence = 0.6 + n["tags"].get("hardworking", 0) * 0.5 - n["tags"].get("lazy", 0) * 0.4
                wage = WAGE.get(n.get("prof") or "", 1.0) * hstep * diligence
                n["wallet"] += wage * 0.92
                treasury += wage * 0.08
                res = PRODUCES.get(n.get("prof") or "")
                if res:
                    stock[res] += 0.25 * hstep * diligence
                    dev += 0.02 * hstep
                if n.get("prof") in ("builder", "mason", "carpenter", "laborer") and job.get("projects"):
                    build += int(6 * hstep * diligence)
            elif loc == "market":
                key = rng.choice(markets) if markets else None
                cost = 1.0 + rng.random() * 2.5
                if n["wallet"] >= cost:
                    n["wallet"] -= cost
                    needs["hunger"] = max(0.0, needs["hunger"] - 0.5)
                    stock["food"] -= 0.2
                    treasury += cost * 0.05
                    if key and stores.get(key, {}).get("owner") and stores[key]["owner"] in npcs:
                        npcs[stores[key]["owner"]]["wallet"] += cost * 0.35
            elif loc == "tavern":
                key = rng.choice(taverns) if taverns else None
                cost = 2.0
                if n["wallet"] >= cost:
                    n["wallet"] -= cost
                    needs["fun"] = min(1.0, needs["fun"] + 0.25 * hstep)
                    needs["thirst"] = max(0.0, needs["thirst"] - 0.4)
                    if key and stores.get(key, {}).get("owner") in npcs:
                        npcs[stores[key]["owner"]]["wallet"] += cost * 0.4
            elif loc == "temple":
                key = "temple"
                needs["fun"] = min(1.0, needs["fun"] + 0.05)
            else:
                key = "street"
                needs["fun"] = min(1.0, needs["fun"] + 0.03 * hstep)
            n["loc"] = {"kind": loc if loc in ("home", "work") else ("visit" if loc in ("market", "tavern", "temple") else "street"), "key": key}
            if key:
                buckets.setdefault(key, []).append(nid)
        buckets_all.append((hour, buckets))
    # ---- social life among people who shared a place
    for hour, buckets in buckets_all:
        for key, ids in buckets.items():
            if len(ids) < 2:
                continue
            rng.shuffle(ids)
            for i in range(0, min(len(ids) - 1, 6), 2):
                a, b = npcs[ids[i]], npcs[ids[i + 1]]
                _interact(a, b, key, hour, rng, now, events, month_s)
    # ---- pregnancies, ageing, deaths, travel
    for nid, n in npcs.items():
        if not n.get("alive", True):
            continue
        preg = n.get("preg")
        if preg and now >= preg.get("due", 1e18):
            events.append({"kind": "birth", "mother": nid, "father": preg.get("father"), "t": now})
            n["preg"] = None
        if job.get("aging", True) or n["age"] < 25.0:
            n["age"] = n["age"] + dt / year_s
            if not job.get("aging", True) and n["age"] > 25.0:
                n["age"] = 25.0
        # Gompertz mortality (per year), small baseline risk from accidents and illness
        yrs = dt / year_s
        hazard = 0.00025 * math.exp(0.085 * n["age"]) + 0.0008
        if rng.random() < 1 - math.exp(-hazard * yrs):
            n["alive"] = False
            n["state"] = "dead"
            cause = "old age" if n["age"] > 70 else rng.choice(["a fever", "an accident at work", "a weak heart", "a fall", "the cough"])
            events.append({"kind": "death", "id": nid, "cause": cause, "t": now})
        if n.get("wants_player", 0) > 0.6 or n.get("fav") or n.get("party"):
            pos = n.get("pos") or [job["town_pos"][0], 64, job["town_pos"][1]]
            pp = job["player_pos"]
            d = math.hypot(pp[0] - pos[0], pp[2] - pos[2])
            if d > 64 and (n.get("party") or n.get("wants_player", 0) > 0.6):
                step_len = min(d - 48, 1.6 * dt)  # walking speed in blocks per game second
                pos = [pos[0] + (pp[0] - pos[0]) / d * step_len, pp[1], pos[2] + (pp[2] - pos[2]) / d * step_len]
                n["pos"] = pos
                n["pos_valid"] = True
                n["loc"] = {"kind": "travel", "key": None}
                n["travel"] = {"to_player": True}
                if math.hypot(pp[0] - pos[0], pp[2] - pos[2]) < 70:
                    events.append({"kind": "arrived_player", "id": nid, "pos": pos})
    # ---- outputs
    hap = []
    homeless = 0
    for nid, n in npcs.items():
        u = upd[nid]
        for k in ("age", "wallet", "needs", "loc", "rel", "partner", "preg", "alive", "state", "pos", "pos_valid", "travel"):
            if k in n:
                u[k] = n[k]
        u["wallet"] = round(n["wallet"], 2)
        u["age"] = round(n["age"], 4)
        if n.get("alive", True):
            nd = n["needs"]
            hap.append(1.0 - (nd["hunger"] + nd["thirst"] + (1 - nd["social"]) + (1 - nd["fun"])) / 4.0)
            if not n.get("home"):
                homeless += 1
    pop = max(1, len(npcs))
    stock["food"] -= pop * 0.05 * hours / 24.0
    return {"tid": job["tid"], "npcs": upd, "events": events, "stock": {k: round(v, 3) for k, v in stock.items()},
            "treasury": round(treasury, 2), "dev": round(dev, 3), "build": build, "happiness": round(sum(hap) / max(1, len(hap)), 3),
            "homeless": homeless, "ms": round((time.time() - t_start) * 1000, 1)}


def _interact(a, b, key, hour, rng, now, events, month_s):
    ra = a.setdefault("rel", {}).setdefault(b["id"], [0.0, 0.0, 0.0])
    rb = b.setdefault("rel", {}).setdefault(a["id"], [0.0, 0.0, 0.0])
    comp = 0.0
    for t in ("outgoing", "kind", "pious", "greedy", "aggressive", "romantic", "adventurous"):
        comp += 1.0 - abs(a["tags"].get(t, 0) - b["tags"].get(t, 0))
    comp = comp / 7.0 - 0.55
    rude = (a["tags"].get("aggressive", 0) + b["tags"].get("aggressive", 0)) * 0.5
    delta = 0.02 + comp * 0.06 - rude * 0.03 + rng.uniform(-0.02, 0.02)
    ra[0] = max(-1.0, min(1.0, ra[0] + delta))
    rb[0] = max(-1.0, min(1.0, rb[0] + delta))
    a["needs"]["social"] = min(1.0, a["needs"]["social"] + 0.12)
    b["needs"]["social"] = min(1.0, b["needs"]["social"] + 0.12)
    # fights between people who loathe each other at the tavern
    if key and ra[0] < -0.5 and (a["tags"].get("aggressive", 0) > a.get("sc", 0.5) or b["tags"].get("aggressive", 0) > b.get("sc", 0.5)) and rng.random() < 0.2:
        events.append({"kind": "fight", "ids": [a["id"], b["id"]], "t": now, "where": key})
        return
    att_ab = max(ra[2], _pair_attraction(a, b))
    att_ba = max(rb[2], _pair_attraction(b, a))
    ra[2], rb[2] = round(att_ab, 3), round(att_ba, 3)
    if att_ab > 0.35 and att_ba > 0.35 and ra[0] > 0.1 and rb[0] > 0.1:
        g = 0.02 * (1 + a["tags"].get("romantic", 0)) * (att_ab + att_ba)
        ra[1] = min(1.0, ra[1] + g)
        rb[1] = min(1.0, rb[1] + g)
        if ra[1] > 0.75 and rb[1] > 0.75 and not a.get("partner") and not b.get("partner") and rng.random() < 0.05:
            a["partner"], b["partner"] = b["id"], a["id"]
            events.append({"kind": "marriage", "ids": [a["id"], b["id"]], "t": now})
    # intimacy: adults alone at home at night, each one willing on their own terms (love, or attraction above self-control)
    if key and key == a.get("home") and key == b.get("home") and (hour >= 21 or hour < 5) and a["age"] >= 18 and b["age"] >= 18:
        wa = max(ra[1] * 1.1 - 0.15, att_ab - a.get("sc", 0.5) + 0.35)
        wb = max(rb[1] * 1.1 - 0.15, att_ba - b.get("sc", 0.5) + 0.35)
        if a["id"] in b.get("kin", []) or b["id"] in a.get("kin", []):
            return
        if wa > 0.55 and wb > 0.55 and rng.random() < 0.25:
            a["needs"]["affection"] = 1.0
            b["needs"]["affection"] = 1.0
            ra[1] = min(1.0, ra[1] + 0.05)
            rb[1] = min(1.0, rb[1] + 0.05)
            mother, father = (a, b) if a["sex"] == "f" else (b, a)
            if mother["sex"] == "f" and father["sex"] == "m" and not mother.get("preg") and 18 <= mother["age"] <= 45:
                fert = 0.12 + mother.get("fert", 0.5) * 0.15
                if rng.random() < fert:
                    mother["preg"] = {"father": father["id"], "t0": now, "due": now + month_s * 9}
                    events.append({"kind": "pregnancy", "ids": [mother["id"], father["id"]], "t": now})
