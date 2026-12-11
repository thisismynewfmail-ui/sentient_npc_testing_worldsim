"""Decision making: utility AI + learned habits + moral comparisons (optionally refined by the LLM).

Every few seconds (or immediately after a salient event) the brain scores
candidate actions.  Scores combine
  * urgency curves of bodily and psychological needs
  * the daily schedule (work hours, meals, bedtime) - the 'compelling' system
  * emotions with their sources (fear -> flee, shame -> hide, anger vs
    self-control -> fight, loneliness -> seek friends)
  * persona tags and values (hardworking, lazy, pious, greedy, curious...)
  * a small per-NPC neural network that learns from experience which kinds of
    actions satisfied it in which situations (habits)
  * moral internal comparisons for actions that cross a line (stealing,
    attacking, intimacy, lying): desire against inhibition; when the LLM brain
    is available it is asked for weights and its reasons are kept as thoughts
"""
from ..core.rng import str_hash
import math
import random

from ..ai.nn import MLP
from ..items import items as I
from ..items import clothing as C
from . import actions as A
from . import society as SOC2
from . import situation as SIT
from . import journey as JOURNEY          # explorers v2: expedition actions and their candidates
from . import display_mind as DM          # the NPC Display Stand: witnesses of a held person, rescuers (sim/display.py)
from . import trauma as TR                # lasting harm from being held in a field: keeping away from whoever did it

GROUPS = ["sleep", "eat", "drink", "hygiene", "work", "shop", "social", "leisure", "dress", "safety", "curiosity", "chores",
          "travel", "worship"]
GI = {g: i for i, g in enumerate(GROUPS)}
# what is pushed aside while someone believes they are held captive (see ai/situation.py: life_on_hold)
LIFE_GROUPS = {"work", "shop", "social", "leisure", "travel", "curiosity", "chores", "worship", "dress"}
N_FEAT = 16

THOUGHTS = {
    "sleep": ["I can barely keep my eyes open.", "Time for bed.", "A good night's sleep would fix me right up."],
    "eat": ["My stomach is growling.", "I should eat something.", "I could really go for some {food}."],
    "drink": ["I'm parched.", "I need a drink of water."],
    "hygiene": ["I really need to wash up.", "I need the privy."],
    "work": ["Back to work - {job} doesn't do itself.", "Better get to the {place}.", "Customers won't wait forever."],
    "shop": ["I need to pick up a few things.", "Let's see what they have in the shops today."],
    "social": ["I wonder how {name} is doing.", "I could use some company.", "I'll go say hello to {name}."],
    "leisure": ["Time to relax a little.", "A drink at the tavern sounds good.", "I need to clear my head."],
    "dress": ["I should change my clothes.", "These aren't the right clothes for this."],
    "safety": ["I don't like this. I need to get away.", "What was that noise?"],
    "curiosity": ["Ooh, what's that?", "Someone dropped something."],
    "chores": ["I should put these things away."],
    "travel": ["It's time I went to {place}."],
    "worship": ["I need to pray.", "The temple will give me peace."],
}


class Brain:
    def __init__(self, npc, rng=None):
        self.npc = npc
        self.rng = rng or random.Random(hash(npc.id) & 0xffffffff)
        hj = npc.d.get("habits")
        self.habits = MLP.from_json(hj) if hj else MLP([N_FEAT, 12, len(GROUPS)], out="linear", seed=str_hash(npc.id) & 0xffff, lr=0.01)
        self.current = None
        self.current_group = None
        self.start_state = None
        self.last_scores = []
        self.moral_cache = {}
        self.cooldown = {}
        self.interrupt = None
        self.cur_score0 = 0.0          # the score the current action was chosen with
        self.started_t = 0.0           # when it was started (clock seconds)

    # ------------------------------------------------------------------
    def features(self, ctx):
        n = self.npc
        tod = ctx.time_of_day()
        v, a = n.mind.mood()
        loc = ctx.location_kind(n)
        w = ctx.weather_here(n)
        return [math.sin(tod * math.tau), math.cos(tod * math.tau), n.body.hunger, n.body.thirst, 1 - n.body.energy, n.body.bladder,
                1 - n.body.hygiene, 1 - n.mind.needs["social"], 1 - n.mind.needs["fun"], 1 - n.mind.needs["purpose"], v * 2 - 1,
                a * 2 - 1, 1.0 if loc == "home" else 0.0, 1.0 if loc == "work" else 0.0, 1.0 if w.get("raining") else 0.0,
                1.0 if w.get("temp_c", 15) < 5 else 0.0]

    def snapshot_state(self):
        n = self.npc
        v, a = n.mind.mood()
        return {"needs": dict(n.mind.needs), "hunger": n.body.hunger, "thirst": n.body.thirst, "energy": n.body.energy,
                "bladder": n.body.bladder, "hygiene": n.body.hygiene, "valence": v}

    def reward(self, before, after):
        r = 0.0
        r += (before["hunger"] - after["hunger"]) * 1.5 + (before["thirst"] - after["thirst"]) * 1.5
        r += (after["energy"] - before["energy"]) * 1.2 + (before["bladder"] - after["bladder"]) * 0.8
        r += (after["hygiene"] - before["hygiene"]) * 0.6
        for k in before["needs"]:
            r += (after["needs"][k] - before["needs"][k]) * 0.8
        r += (after["valence"] - before["valence"]) * 1.5
        return max(-1.0, min(1.0, r))

    # ------------------------------------------------------------------
    def schedule(self, ctx):
        """Where the person 'should' be by the clock: returns dict of weights."""
        n = self.npc
        h = ctx.hour()
        sh = n.d.get("sched") or {}
        wake = sh.get("wake", 6.5)
        bed = sh.get("bed", 22.0)
        ws, we = sh.get("work", (8.0, 17.0))
        night = h >= bed or h < wake
        workday = ctx.day() % 6 != 5  # one rest day in six
        working = workday and ws <= h < we and n.profession and n.age >= 16
        meal = any(abs(h - m) < 0.75 for m in (wake + 0.5, 12.5, 18.5))
        return {"night": night, "working": working, "meal": meal, "evening": we <= h < bed, "h": h}

    def candidates(self, ctx):
        n = self.npc
        b = n.body
        m = n.mind
        tags = n.tags
        sch = self.schedule(ctx)
        out = []

        def add(score, cls, why, **kw):
            if score > 0.02:
                out.append([score, cls, why, kw])
        # --- held in a Display Stand's field: nothing else is possible (sim/display.py, ai/display_mind.py)
        if n.d.get("display"):
            add(6.0, A.Displayed, "I'm held in the field", stand=list(n.d["display"]["at"]))
            return out
        # --- emergencies -------------------------------------------------
        fear = m.emotions.get("fear", 0.0)
        threat = ctx.threat_of(n)
        # survival needs that eventually outweigh fear and hiding
        dire = max(b.thirst - 0.6, b.hunger - 0.75, max(0.0, 36.0 - b.temp) * 0.5, 0.0)
        # a dangerous animal about (in view, or someone cried out about it): guards, soldiers and hunters - and the brave,
        # with a weapon if they have one - go after it; everyone else gets indoors and shuts the door (and that, not
        # running off anywhere, is what they do when it comes for them: Flee is what is left with no door near)
        courage = n.stats.get("courage", 0.5)
        protector = ctx.protector(n) if hasattr(ctx, "protector") else \
            (n.age >= 16 and b.health() > 0.4 and n.profession in ("guard", "soldier", "hunter"))
        near_beast = ctx.beast_near(n) if hasattr(ctx, "beast_near") else None
        scared = fear > courage * 0.9 or b.health() < 0.4
        fighting_fit = protector and fear < courage + 0.25 and b.health() > 0.45 and not scared
        inside = bool(near_beast) and not n.sleeping and ctx.indoors(n)
        can_shelter = bool(near_beast) and not n.sleeping and not inside
        shelter = can_shelter and not fighting_fit              # (a guard who lost heart gets in too)
        stay_in = inside and not fighting_fit                    # already in: they stay in (no stepping out to the well)
        if threat and ctx.is_vermin(threat, n) and n.age >= 10 and b.health() > 0.5 \
                and fear < 0.75 + n.stats.get("courage", 0.5) * 0.4:
            # a rat or a scorpion is chased off with a boot, not fled from
            add(1.7, A.Fight, "Shoo! Get away!", target=threat)
        elif threat and fear > 0.35 and not (can_shelter and ctx.is_creature(threat)):
            if scared:
                add(1.6 + fear, A.Flee, "I'm scared of %s" % ctx.name_of(threat), threat=threat)
        if protector:
            beast = ctx.hostile_in_view(n, 26)
            if beast:
                add(1.8 if n.profession in ("guard", "soldier") else 1.5, A.Fight, "Get away from them!", target=beast)
            elif near_beast and n.profession in ("guard", "soldier"):
                where = ctx.known_pos(n, near_beast[0], 60.0)     # cried out about, or the bell: the guards turn out
                if where:
                    add(1.45, A.Investigate, "%s - where?" % ctx.name_of(near_beast[0]).capitalize(), pos=where)
        if shelter:
            add(1.7 + fear, A.Shelter, "%s about - I have to get inside" % ctx.name_of(near_beast[0]).capitalize(),
                threat=near_beast[0])
            if threat and ctx.is_creature(threat) and fear > 0.35:
                add(0.9 + fear * 0.5, A.Flee, "I'm scared of %s" % ctx.name_of(threat), threat=threat)   # no door to get to
        elif stay_in:
            add(1.6 + fear - dire * 2.0, A.Shelter, "%s out there - I'm staying in" % ctx.name_of(near_beast[0]).capitalize(),
                threat=near_beast[0], stay=True)
        bleed = b.bleeding() if hasattr(b, "bleeding") else 0.0
        if bleed > 0.2:
            # (not out in the street with the beast that did it still about: that is done once they are in)
            add((1.25 + min(1.0, bleed / 4.0)) * (0.6 if shelter else 1.0), A.TreatWounds, "I'm bleeding", )
        anger = m.emotions.get("anger", 0.0)
        # a grudge only turns into blows from someone old enough to fight (as when cornered): a toddler who saw their
        # mother led away on a chain doesn't go for the one holding it
        foe = ctx.grudge_target(n) if n.age >= 14 else None
        if foe:
            dislike = -m.rel_of(foe)["like"]
            # an attack happens when dislike and anger together outweigh self-control
            drive = dislike * 0.6 + anger * 0.8 + n.tags.get("aggressive", 0) * 0.3
            brake = n.stats.get("self_control", 0.5) + n.values.get("violence", 0.2) * -0.3 + (0.25 if ctx.guards_near(n) else 0)
            w = self.moral("attack", foe, drive, brake, ctx)
            if w > 0:
                add(1.2 + w, A.Fight, "%s has pushed me too far" % ctx.name_of(foe), target=foe)
        shame_need = ctx.shame_pressure(n)
        bare = n.modesty_exposure()
        if bare > 0.2 and ctx.pocket_clothes(n):
            add(2.6 + shame_need, A.PutOn, "I've got clothes right here")       # first things first
        elif bare > 0.25:
            # nothing to hand: get something to wear from wherever they know of - lying about, a friend right here, a
            # clothier they can afford, or home.  Being cold makes it all the more pressing (clothes are warmth too)
            src = ctx.clothes_source(n)
            if src:
                kind, data = src
                minds = 0.35 + n.values.get("modesty", 0.5) * 0.9
                want = 1.2 + (shame_need * 0.8 + bare * 0.8) * minds + getattr(b, "cold_stress", 0.0) * 0.7
                if kind == "ground":
                    add(want, A.PickUp, "There's something there I can put on", item=data["item"])
                elif kind == "friend":
                    add(want * 0.97, A.AskClothes, "%s can lend me something" % ctx.name_of(data["other"]), other=data["other"])
                elif kind == "shop":
                    add(want * 0.93, A.BuyAt, "I'll buy something to wear", anchor=data["anchor"], building=data["building"], want="clothes")
                elif kind == "home":
                    add(want * 0.95, A.Hide, "Home to get dressed", reason="shame")
        if shame_need > 0.25 and not A.Hide.pressing(n, "shame", entering=True):
            # the colder, thirstier or hungrier they are, the less hiding matters next to seeing to that
            needy = max(0.0, getattr(b, "cold_stress", 0.0) - 0.45, b.thirst - 0.7, b.hunger - 0.8, (36.4 - b.temp) * 0.6)
            add(1.4 + shame_need - needy * 2.5, A.Hide, "Everyone can see me like this!", reason="shame")
        # shut in and knowing it, there is nowhere to hide: the fear goes into getting out, calling for help or a corner
        # to huddle in (Brain._captive) - a hiding place inside the cell (Hide can't be broken off) kept them crouched
        # there long after a way out had opened
        shut_in = (getattr(n, "situ", None) or {}).get("encl") is not None and (n.d.get("captive") or {}).get("b", 0.0) >= 0.3
        if fear > 0.6 and not threat and not shut_in:
            add(0.9 + fear * 0.5 - dire * 2.5, A.Hide, "I need to hide", reason="fear")
        drop = ctx.stuck_high(n)
        if drop:
            add(2.5, A.GetDown, "I'm stuck up here", drop=drop)
        # once held in a Display Stand's field, and it still haunts them: keep away from the one who did it (ai/trauma.py)
        if n.d.get("trauma"):
            TR.candidates(ctx, n, add)
        # underdressed and minding it: they keep away from people (no company, chats, visits, outings or curiosity)
        exposed = n.modesty_exposure() > 0.25 and n.values.get("modesty", 0.5) > 0.25
        noise = None if exposed else ctx.recent_noise(n)
        if noise and n.profession in ("guard", "soldier") and noise[2] in ("scream", "help", "fight", "gunshot", "shout", "bang", "alarm") \
                and fear < 0.8:
            add(1.45, A.Investigate, "Trouble - %s" % noise[2], pos=noise[0])      # guards run toward screams
        elif noise and noise[2] != "alarm" and (n.tags.get("curious", 0) > 0.3 or n.profession == "guard" or ctx.hour() > 21) \
                and fear < 0.5:
            add(0.6 + noise[1] * 0.5 + n.tags.get("curious", 0) * 0.2, A.Investigate, "What was that %s?" % noise[2], pos=noise[0])
        # --- body ---------------------------------------------------------
        sleepy = (1 - b.energy) ** 1.4 + (0.55 if sch["night"] else 0.0) * (1.2 - n.tags.get("impulsive", 0) * 0.3)
        bed = ctx.my_bed(n)
        if bed and sleepy > 0.3:
            add(sleepy, A.Sleep, "Time to sleep", anchor=bed)
        if sleepy > 0.85 and (not bed or ctx.now() < self.cooldown.get("sleep", 0)):
            # can't get to a bed (or haven't one): sleep wherever is sheltered rather than drop where they stand
            add(sleepy * 0.9, A.SleepRough, "I'll just rest here")
        hunger = b.hunger ** 1.3 * 1.25 + (0.15 if sch["meal"] else 0)
        if hunger > 0.15:
            if ctx.best_food(n) is not None:
                add(hunger, A.Eat, "I'm hungry")
            else:
                pantry = ctx.home_pantry(n)
                if pantry:
                    add(hunger * 0.95, A.FetchFood, "There's food at home", anchor=pantry)
                vend = ctx.find_vendor(n, "food")
                if vend and n.wallet > 1:
                    add(hunger * 0.85, A.BuyAt, "I'll buy something to eat", anchor=vend[1], building=vend[0], want="food")
        thirst = b.thirst ** 1.3 * 1.3
        if thirst > 0.15:
            if ctx.best_food(n, drink=True) is not None:
                add(thirst, A.Eat, "I'm thirsty", drink=True)
            else:
                src = ctx.find_water(n)
                if src:
                    add(thirst * (0.8 if src.get("natural") else 0.9), A.DrinkAt,
                        "I'll drink at the river" if src.get("natural") else "I need water", anchor=src)
                pantry = ctx.home_pantry(n, drink=True)
                if pantry:
                    add(thirst * 0.88, A.FetchFood, "There's something to drink at home", anchor=pantry, drink=True)
                vend = ctx.find_vendor(n, "drink")
                if vend and n.wallet > 1:
                    add(thirst * 0.8, A.BuyAt, "I'll buy something to drink", anchor=vend[1], building=vend[0], want="drink")
        # --- warmth & shelter: shivering, or caught in cold rain, sends people indoors and to the fire
        cold = getattr(b, "cold_stress", 0.0)
        danger = max(0.0, 36.3 - b.temp) * 1.6                     # the core itself cooling: urgent
        wx = ctx.weather_here(n)
        soaked = wx.get("raining") and not wx.get("sheltered") and wx.get("temp_c", 18) < 14
        if cold > 0.45 or danger > 0 or soaked:
            spot = ctx.warm_spot(n)
            if spot:
                add(cold * cold * 0.55 + danger + (0.3 if soaked else 0.0) + max(0.0, getattr(b, "wet", 0.0) - 0.3) * 0.3, A.WarmUp,
                    "I'm freezing" if danger > 0 or cold > 0.85 else ("I should get out of this rain" if soaked else "I'm cold"), anchor=spot)
        if b.bladder > 0.55:
            fx = ctx.find_fixture(n, "toilet")
            if fx:
                add(b.bladder ** 2 * 1.4, A.UseFixture, "Nature calls", anchor=fx)
        if b.hygiene < 0.4:
            fx = ctx.find_fixture(n, "bath") or ctx.find_fixture(n, "sink")
            if fx:
                add((1 - b.hygiene) ** 2 * 0.8 * (0.6 + n.tags.get("neat", 0)), A.UseFixture, "I should wash", anchor=fx)
        # --- work ---------------------------------------------------------
        job = ctx.job_target(n)
        if job and n.age >= 16:
            wscore = (0.75 if sch["working"] else 0.05) * (0.7 + n.tags.get("hardworking", 0) * 0.5 - n.tags.get("lazy", 0) * 0.5)
            wscore += (1 - m.needs["purpose"]) * 0.25 + (1 - m.needs["money"]) * 0.2
            wscore *= max(0.2, b.energy)
            cls, kw = job
            add(wscore, cls, "Work to do", **kw)
        proj = ctx.swarm_project(n)
        if proj and n.age >= 16:
            willing = ctx.willing(n, "build")
            trade = n.profession in ("builder", "mason", "carpenter", "laborer")
            from . import buildmind as BM
            joined = BM.why_joined(n, willing, n.d.get("build_signal", 0.0))
            kind = (proj[1].get("spec") or {}).get("kind") or proj[1].get("kind", "building")
            add(willing * 0.6 + (0.3 if trade and sch["working"] else 0), A.Build,
                ("The town needs hands on the new %s" % kind) if proj[1].get("kind") != "addition" else "Let's brighten up the street",
                project=proj[1], town=proj[0], joined=joined)
        # a store owner whose town now has the refined materials improves their profession block
        if job and n.age >= 18 and sch["working"] and hasattr(ctx, "station_to_upgrade"):
            sta = ctx.station_to_upgrade(n)
            if sta:
                add(0.55 + n.tags.get("ambitious", 0) * 0.3 + n.tags.get("hardworking", 0) * 0.2, A.UpgradeStation,
                    "My %s could be so much better" % sta.get("station", "station").replace("_", " "), anchor=sta)
        # --- feelings the body has to let out (more for the expressive, less for the composed) ----------------
        expressive = 0.6 + n.tags.get("impulsive", 0) * 0.4 + n.tags.get("outgoing", 0) * 0.2 + n.tags.get("anxious", 0) * 0.2 \
            - n.tags.get("disciplined", 0) * 0.3 - n.tags.get("calm", 0) * 0.2
        emo = m.emotions
        sad = max(emo.get("grief", 0), emo.get("sadness", 0) * 0.9, emo.get("loneliness", 0) * 0.85)
        if sad > 0.55 and fear < 0.5:
            if sad > 0.8 and (emo.get("grief", 0) > 0.6 or emo.get("loneliness", 0) > 0.75):
                add((sad - 0.4) * 1.6 * expressive, A.Emote, "I can't bear it", kind="despair",
                    line=random.choice(["Why...?", "No, no, no...", "I can't do this anymore...", None]))
            else:
                add((sad - 0.45) * 1.3 * expressive, A.Emote, "I just need to cry", kind="cry")
        if emo.get("joy", 0) > 0.82 and fear < 0.3:
            add((emo["joy"] - 0.7) * 1.6 * expressive, A.Emote, "I could dance!", kind="joy" if n.age < 60 else "giddy",
                line=random.choice(["Yes!", "What a day!", None, None, None]))
        if emo.get("anger", 0) > 0.7 and not foe:            # no one they would go for: it comes out another way
            add((emo["anger"] - 0.55) * 1.2 * expressive, A.Emote, "I'm so angry I could scream", kind="rage",
                line=random.choice(["Argh!", "Unbelievable!", "I've had it!", None]))
        if emo.get("boredom", 0) > 0.75 and n.age < 25:
            add((emo["boredom"] - 0.6) * 0.8, A.Emote, "Ugh, so boring", kind="sulk")
        # --- someone underdressed in sight: look away or stare, a remark, a coat offered, a guard fetched ---------------
        seen_x = n.d.get("exposed_seen")
        if seen_x and bare < 0.25 and n.age >= 6 and fear < 0.6:
            now = ctx.now()
            cd = n.d.setdefault("exposed_react", {})
            for tid in list(seen_x):
                t0, ex, pub = seen_x[tid]
                if now - t0 > 30.0:
                    seen_x.pop(tid, None)
                    continue
                if now - t0 > 5.0 or not ctx.known_pos(n, tid, 6.0):
                    continue
                r = m.rel.get(tid) or {}
                close = bool(r.get("kin")) or r.get("like", 0) > 0.35 or r.get("romance", 0) > 0.4
                kindness = max(n.tags.get("kind", 0), n.tags.get("agreeable", 0))
                if (kindness > 0.35 or close) and n.age >= 12 and ctx.can_spare(n, tid):
                    add(0.75 + kindness * 0.5 + (0.45 if close else 0.0) + ex * 0.35, A.OfferClothes,
                        "%s needs something to wear" % ctx.name_of(tid), target=tid)
                if now - cd.get(tid, -1e9) > 90.0:
                    away = n.values.get("modesty", 0.5) > 0.6 or n.tags.get("shy", 0) > 0.5 or n.age < 13
                    add(0.55 + ex * 0.55, A.ReactTo, "Oh!", target=tid, away=away, line=ctx.exposed_lines(n, tid, ex))
                if pub and ex > 0.6 and (n.tags.get("lawful", 0) > 0.5 or n.tags.get("pious", 0) > 0.5) \
                        and not (n.d.get("indecency_reported") or {}).get(tid):
                    n.d.setdefault("indecency_reported", {})[tid] = now
                    ctx.report_indecency(n, tid)
        # --- someone held in a Display Stand's field in sight (a look, pleading with the captor), or a strange device
        # come across (the curious look it over): ai/display_mind.py
        if n.d.get("display_seen") or n.d.get("device_nudge"):
            DM.witness_candidates(ctx, n, add)
        # --- company: had enough of people / missing them ---------------------------
        crowd = SOC2.crowded(n)
        if crowd > 0.25 and getattr(n, "near_people", 0) > 1.0 and not sch["night"]:
            add(crowd ** 1.5 * 0.9 + n.tags.get("loner", 0) * 0.15, A.SeekSolitude,
                "I need some space" if crowd < 0.7 else "I can't stand all these people", )
        lone = SOC2.lonely(n)
        if lone > 0.25 and getattr(n, "near_people", 0) < 0.25 and not n.sleeping and not exposed:
            if lone > 0.65 and SOC2.loudness(n) > 0.35 and not sch["night"]:
                add(0.3 + lone * 0.6 * SOC2.loudness(n), A.CallOut, "Is anyone there?")
            add(0.25 + lone * 0.75, A.SeekCompany, "I could do with some company")
        # --- intentions from memory: report what was seen, visit what was found, chase what was reported ------------
        rep = m.intents.top("report")
        if rep and n.age >= 10:
            add(0.45 + rep["w"] * 0.7, A.ReportCrime, "Someone needs to know what %s did" % ctx.name_of(rep.get("target")), intent=rep)
        if n.profession in ("guard", "soldier"):
            pur = m.intents.top("pursue")
            if pur and ctx.entity_pos(pur.get("target")):
                add(0.7 + pur["w"] * 0.8, A.Pursue, "I'm after %s" % ctx.name_of(pur.get("target")), intent=pur)
        ans = m.intents.top("answer")
        if ans and not n.sleeping and (ans.get("data") or {}).get("pos") and not exposed:
            add(0.3 + ans["w"] * 0.6, A.SeekCompany, "Someone's calling - I'll go and see", pos=ans["data"]["pos"])
            if ctx.entity_pos(ans.get("target")) and math.dist(ctx.entity_pos(ans["target"]), n.pos) < 6:
                m.intents.drop(ans)
        vis = m.intents.top("visit")
        if vis and not sch["working"] and not sch["night"] and not exposed:
            add(0.2 + vis["w"] * 0.5, A.Visit, "Let's see what that new place is like", intent=vis)
        # --- dress --------------------------------------------------------
        outfit_need = ctx.outfit_mismatch(n, sch)
        if outfit_need:
            wd = ctx.my_wardrobe(n)
            if wd:
                add(outfit_need[0], A.ChangeClothes, outfit_need[2], anchor=wd, outfit=outfit_need[1])
            elif C.in_nightwear(n.outfit):
                spot = ctx.dress_spot(n)           # a home with no wardrobe: out of the nightwear by the bed, where it went on
                if spot:
                    add(outfit_need[0], A.ChangeClothes, outfit_need[2], spot=spot, outfit=outfit_need[1])
        # --- social & leisure ----------------------------------------------
        social = (1 - m.needs["social"]) * (0.6 + n.tags.get("outgoing", 0) * 0.6 - n.tags.get("shy", 0) * 0.3)
        social += m.emotions.get("loneliness", 0) * 0.4 + m.emotions.get("sadness", 0) * 0.2
        social = social * (0.35 + 0.65 * m.company) + SOC2.lonely(n) * 0.5      # tired of people: less chat
        if m.intents.top("tell") or m.mem.tellable(ctx.now(), None, k=1):
            social += 0.12 + n.tags.get("outgoing", 0) * 0.15                    # news to share
        if social > 0.15 and not sch["night"]:
            other = ctx.pick_social_target(n)
            if other:
                add(social, A.Socialize, "I'd like to talk to %s" % ctx.name_of(other), other=other)
        fun = (1 - m.needs["fun"]) * 0.7 + m.emotions.get("boredom", 0) * 0.5
        if fun > 0.15 and (sch["evening"] or not sch["working"]) and not sch["night"] and not exposed:
            for score_mul, choice in ctx.leisure_options(n):
                add(fun * score_mul, choice[0], choice[1], **choice[2])
        piety = n.tags.get("pious", 0)
        if piety > 0.3 and m.needs["spirituality"] < 0.6:
            pew = ctx.find_seat(n, "worship")
            if pew:
                add((1 - m.needs["spirituality"]) * piety * 1.1, A.SitAt, "I should pray", anchor=pew, what="pray")
        # --- curiosity: sticks, rocks, dropped things ------------------------------------
        item = ctx.interesting_item(n)
        if item:
            eid, inst, owner = item
            desire = 0.3 + n.tags.get("curious", 0) * 0.3 + (0.4 if n.age < 13 else 0) + (I.value_of(inst) / 50.0) * n.tags.get("greedy", 0)
            if owner and owner != n.id:
                brake = n.values.get("honesty", 0.5) + n.stats.get("self_control", 0.5) * 0.5 + ctx.observers(n) * 0.3
                w = self.moral("steal", owner, desire, brake, ctx)
                if w > 0:
                    add(0.5 + w, A.PickUp, "Nobody will miss it", item=eid)
            else:
                add(desire * 0.8, A.PickUp, "Ooh, a %s" % I.name_of(inst).lower(), item=eid)
        if n.inv.slots.count(None) < 4:
            st = ctx.home_storage(n)
            if st:
                add(0.35 + n.tags.get("neat", 0) * 0.3, A.StoreItems, "My pockets are full", anchor=st)
        # --- party / following ----------------------------------------------------
        follow = ctx.follow_target(n)
        if follow:
            # loyal, but not to the point of dying of thirst: pressing needs come first, then back to them
            # (a full bladder is handled by its own candidate when there is a toilet; it doesn't end loyalty)
            worst = max(b.thirst, b.hunger, 1.0 - b.energy, getattr(b, "cold_stress", 0.0) * 0.8)
            fs = 1.1 - max(0.0, worst - 0.35) * 2.0
            if ctx.now() < n.d.get("follow_commit", 0) and b.thirst < 0.85 and b.hunger < 0.9 and b.energy > 0.12:
                fs = max(fs, 1.35)                    # just agreed to come along: they mean it
            add(fs, A.Follow, "I'm with %s" % ctx.name_of(follow), target=follow)
        trip = None if exposed else ctx.travel_wish(n)
        if trip:
            add(trip[0], A.Travel, trip[1], dest=trip[2], dest_town=trip[3])
        add(0.12, A.Wander, "Let's stretch my legs")
        add(0.08, A.Idle, "Just a moment")
        # --- explorers v2: out on an expedition (or a miner who saw ore in the rock): see ai/journey.py -------------
        JOURNEY.candidates(self, ctx, n, out, add, sch, exposed)
        # --- on a chain: nothing else happens while someone holds it ---------------------------------------------
        holder = ctx.leash_holder(n) if hasattr(ctx, "leash_holder") else None
        if holder and not n.body.unconscious:
            add(6.0, A.Leashed, "I'm on a chain", holder=holder)
        # --- held against their will, shut in, cornered - or someone else is, and calling for help ------------
        if hasattr(ctx, "situation"):
            sit = ctx.situation(n)
            hold = SIT.life_on_hold(n)
            if hold > 0:
                for c in out:
                    if c[1].group in LIFE_GROUPS or c[1] in (A.Wander, A.Idle):
                        c[0] *= 1.0 - hold                 # life is on hold: work, errands, visits, idle strolls
            self._captive(ctx, n, sit, add, fear)
            if sit.get("b", 0.0) < 0.2 and getattr(ctx, "captives", None):
                self._rescue(ctx, n, add)
            if sit.get("b", 0.0) < 0.2 and getattr(ctx, "displayed", None):
                DM.rescue_candidates(ctx, n, add)          # someone held in a Display Stand's field: free them
        return out

    def _captive(self, ctx, n, sit, add, fear):
        """What someone does who believes they are held (or is cornered): see ai/situation.py for the belief."""
        b_ = sit.get("b", 0.0)
        fr = sit.get("frantic", 0.0)
        hope = sit.get("hope", 1.0)
        reg = sit.get("encl")
        tags = n.tags
        courage = n.stats.get("courage", 0.5)
        did = sit.setdefault("did", {})
        now = ctx.now()
        cur = type(self.current) if self.current is not None else None
        add0 = add

        def add(score, cls, why, **kw):
            # what they just tried counts for less for a while (they try something else: shout, search, plead...)
            t = did.get(cls.name)
            if t is not None and cls is not cur:
                score -= 0.45 * max(0.0, 1.0 - (now - t) / 35.0)
            add0(score, cls, why, **kw)
        # cornered: danger close and nowhere to run - the brave turn and fight, the rest make themselves small
        cor = sit.get("cornered")
        if cor:
            if courage + tags.get("aggressive", 0) * 0.5 > 0.75 and n.age >= 14 and n.body.health() > 0.35:
                add(1.9 + fear * 0.3, A.Fight, "I'm cornered - I'll fight!", target=cor)
            else:
                add(1.75 + fear * 0.4, A.Cower, "There's nowhere to run", threat=cor)
        if b_ < 0.3:
            return
        cap = n.d.get("captive") or {}
        cp = sit.get("captor")                   # (id, distance) while they can see whoever holds them
        lead = ctx.escape_leader(n) if hasattr(ctx, "escape_leader") else None
        if reg is not None:
            br = SIT.best_breach(n, reg)
            brave = courage + tags.get("aggressive", 0) * 0.4 + tags.get("rebellious", 0) * 0.3
            tries = cap.get("tries", 0)
            if cp and cp[1] < 6.0 and fear > 0.45 and courage < 0.55:
                add(1.3 + fear * 0.6, A.Cower, "Stay away from me!", threat=cp[0])
            if cp and cp[1] < 12.0 and n.age >= 6:
                add(1.05 + b_ * 0.5 + (0.25 if hope < 0.6 else 0.0), A.Plead, "Maybe they'll listen", captor=cp[0])
            # nobody kicks a door in before trying it: first the handle, a fist on it and a shout through it (Escape,
            # 'search'); breaking out comes once that has failed - for the bold after one try, for anyone after a few,
            # and at once only in a panic
            if br is not None and n.age >= 10 and ((brave > 0.55 and tries >= 1) or fr > 0.45 or tries >= 2):
                add(1.1 + b_ * 0.7 + fr * 0.45 - (0.35 if cp and cp[1] < 5.0 else 0.0), A.BreakOut,
                    "I'll kick the door in" if br["kind"] == "door" else "I'll break my way out", breach=br)
            if hope > 0.25:
                add(0.95 + b_ * 0.6 + fr * 0.3, A.Escape, "There must be a way out", mode="search")
            add(0.75 + b_ * 0.45 + fr * 0.45 + (0.2 if n.age < 13 else 0.0), A.CallForHelp, "Somebody has to hear me")
            if lead:
                lid, lbr = lead
                lo = ctx.npc(lid) if hasattr(ctx, "npc") else None
                if lbr is not None and n.age >= 10 and lo is not None and A.feet_cell(lo) not in reg.cells:
                    # someone outside is breaking in to get them out: push from this side - help is right there, so
                    # it comes before anything else they were trying
                    add(1.5 + b_ * 0.6, A.BreakOut, "Someone's breaking in - I'll help from this side!", breach=lbr)
                elif lbr is not None and n.age >= 10:
                    add(1.2 + b_ * 0.6, A.BreakOut, "I'll help %s" % ctx.name_of(lid), breach=lbr)
                else:
                    add(0.9 + b_ * 0.5, A.Follow, "Stay with %s" % ctx.name_of(lid), target=lid, until=40.0)
            if hope < 0.35 and fr < 0.5:
                add(0.8 + (0.35 - hope) * 1.5, A.Emote, "Nobody's coming", kind="despair",
                    line=random.choice(["Nobody's coming...", "I'm never getting out of here.", None]))
                add(0.7 + (0.35 - hope), A.Cower, "I just want to go home", threat=None)
        else:
            # out in the open, but held all the same (set down here by someone, herded with others dressed alike, a
            # collar): get away - home, or anywhere away from them - together if others are going
            chained = bool((n.d.get("collar") or {}).get("hook"))
            if cp and cp[1] < 5.0 and fear > 0.55 and courage < 0.45:
                add(1.2 + fear * 0.5, A.Cower, "Don't hurt me...", threat=cp[0])
            if lead and lead[1] is None and courage < 0.6 and not chained:
                add(1.05 + b_ * 0.6, A.Follow, "Stay with %s" % ctx.name_of(lead[0]), target=lead[0], until=30.0)
            if chained:
                # chained to a wall: pulling at it now and then, shouting for someone to come, and in the end despair
                if hope > 0.3:
                    add((0.95 + b_ * 0.8 + fr * 0.4) * 0.6, A.Escape, "Maybe it'll give this time", mode="away")
                add(0.8 + b_ * 0.5 + fr * 0.4, A.CallForHelp, "Somebody has to hear me")
                if hope < 0.35 and fr < 0.5:
                    add(0.8 + (0.35 - hope) * 1.5, A.Emote, "Nobody's coming", kind="despair",
                        line=random.choice(["Nobody's coming...", "I'm never getting out of here.", None]))
                    add(0.7 + (0.35 - hope), A.Cower, "I just want to go home", threat=None)
            else:
                add(0.95 + b_ * 0.8 + fr * 0.4, A.Escape, "I have to get away from here", mode="away")
            if cp and cp[1] < 10.0 and b_ > 0.5:
                add(0.85 + b_ * 0.4, A.Plead, "Let me go", captor=cp[0])

    def _rescue(self, ctx, n, add):
        """Someone is shut in and calling for help (or can be seen): the dutiful, the kind and the brave go and
        break them out."""
        if n.age < 16 or n.body.health() < 0.4:
            return
        res = ctx.rescue_target(n)
        if not res:
            return
        cid, br, stand = res
        r = n.mind.rel.get(cid) or {}
        duty = (0.6 if n.profession in ("guard", "soldier") else 0.0) + n.tags.get("kind", 0) * 0.4 + n.stats.get("courage", 0.5) * 0.4 \
            + max(0.0, r.get("like", 0.0)) * 0.5 + (0.4 if r.get("kin") else 0.0)
        if duty > 0.45:
            add(0.9 + duty * 0.6, A.BreakOut, "%s needs help!" % ctx.name_of(cid), breach=br, stand=stand, rescue=cid)

    # ------------------------------------------------------------------
    def moral(self, kind, other, drive, brake, ctx):
        """Moral internal comparison: positive => act.  The LLM may refine the weight asynchronously."""
        key = (kind, other)
        cached = self.moral_cache.get(key)
        now = ctx.now()
        if cached and now - cached[1] < 300:
            return cached[0]
        w = drive - brake
        if abs(w) < 0.25 and ctx.llm_ok():
            ctx.ask_moral(self.npc, kind, other, drive, brake, lambda weight, reason: self._moral_cb(key, weight, reason, ctx))
        self.moral_cache[key] = (w, now)
        self.npc.debug["moral_" + kind] = {"drive": round(drive, 3), "brake": round(brake, 3), "w": round(w, 3)}
        return w

    def _moral_cb(self, key, weight, reason, ctx):
        self.moral_cache[key] = (weight, ctx.now())
        if reason:
            self.npc.mind.think(ctx.now(), reason)

    # ------------------------------------------------------------------
    def decide(self, ctx, force=False):
        n = self.npc
        cands = self.candidates(ctx)
        if not cands:
            return None
        feats = self.features(ctx)
        habit = self.habits.predict(feats)
        for c in cands:
            g = c[1].group if c[1].group in GI else "leisure"
            c[0] *= 0.85 + 0.3 * max(-0.5, min(1.0, habit[GI.get(g, 0)] + 0.5))
            c[0] *= 0.9 + 0.2 * self.rng.random()
            cd = self.cooldown.get(c[1].name)
            if cd and ctx.now() < cd:
                c[0] *= 0.25
        cands.sort(key=lambda c: -c[0])
        self.last_scores = [(round(c[0], 3), c[1].name, c[2]) for c in cands[:8]]
        best = cands[0]
        cur = self.current
        if cur is not None and force:
            # an interrupt (a scream, a gunshot, a blow): only something urgent replaces an action that can't be
            # dropped, and only something clearly better replaces one that can
            cur_score = next((c[0] for c in cands if c[1] is type(cur)), self.cur_score0 * 0.75)
            if type(cur) is best[1] or (not cur.interruptible and best[0] < 1.5) or (cur.interruptible and best[0] < cur_score + 0.25):
                return cur
        if cur is not None and not force:
            cur_score = next((c[0] for c in cands if c[1] is type(cur)), None)
            if cur_score is None:
                # not offered this time round (its reason may come and go): it keeps most of what it started with
                # rather than counting for nothing - otherwise two near-equal choices take turns every second
                cur_score = self.cur_score0 * 0.75
            # commitment: something just begun is only dropped for something clearly better, so two needs pulling
            # against each other (the cold and the shame, the party and the fire) take turns slowly, not every second
            age = ctx.now() - self.started_t
            margin = 0.25 + (0.5 * (1.0 - age / 8.0) if age < 8.0 else 0.0)
            if not cur.interruptible or best[0] < cur_score + margin or type(cur) is best[1]:
                return cur
        for score, cls, reason, kw in cands[:4]:
            act = cls(**kw)
            if self.switch(act, ctx):
                self.cur_score0 = score
                self.think_about(cls.group, reason, kw, ctx)
                return act
            self.cooldown[cls.name] = ctx.now() + 20
        return None

    def switch(self, act, ctx):
        n = self.npc
        if n.d.get("display") and not getattr(act, "display_ok", False):
            return False                      # held in a field: nothing pulls them out of it (sim/display.py)
        if self.current is not None:
            self.finish(ctx, interrupted=True)
        try:
            ok = act.start(n, ctx)
        except Exception as e:
            n.debug["action_error"] = "%s: %s" % (act.name, e)
            ok = False
        if not ok:
            act.stop(n, ctx)
            return False
        self.current = act
        self.current_group = act.group
        st = getattr(n, "situ", None)
        if st is not None:
            st.setdefault("did", {})[act.name] = ctx.now()
        self.cur_score0 = 1.0                  # chosen outside decide (a request, an order): firmly meant
        self.started_t = ctx.now()
        self.start_state = self.snapshot_state()
        n.d["activity"] = act.label
        return True

    def finish(self, ctx, interrupted=False, ok=None):
        n = self.npc
        act = self.current
        if act is None:
            return
        try:
            act.stop(n, ctx)
        except Exception:
            pass
        if ok is not None and not interrupted and hasattr(ctx, "on_action_end"):
            ctx.on_action_end(n, act, ok)              # what worked (or didn't) is remembered
        if self.start_state is not None and act.group in GI:
            r = self.reward(self.start_state, self.snapshot_state())
            if interrupted:
                r *= 0.5
            feats = self.features(ctx)
            pred = self.habits.predict(feats)
            target = list(pred)
            target[GI[act.group]] = r
            self.habits.learn(feats, target)
            n.debug["last_reward"] = (act.name, round(r, 3))
        self.current = None
        self.start_state = None

    def think_about(self, group, reason, kw, ctx):
        n = self.npc
        if reason and self.rng.random() < 0.6:
            n.mind.think(ctx.now(), reason if reason.endswith((".", "!", "?")) else reason + ".")
        else:
            opts = THOUGHTS.get(group) or ["Hm."]
            line = self.rng.choice(opts)
            line = line.replace("{food}", self.rng.choice(["bread", "stew", "cheese", "pie"])).replace(
                "{job}", (n.profession or "work").replace("_", " ")).replace("{place}", "shop").replace(
                "{name}", ctx.name_of(kw.get("other")) if kw.get("other") else "someone")
            n.mind.think(ctx.now(), line)

    def step(self, ctx, dt):
        n = self.npc
        act = self.current
        if act is None:
            return
        try:
            st = act.step(n, ctx, dt)
        except Exception as e:
            n.debug["action_error"] = "%s: %s" % (act.name, e)
            st = "fail"
        if st in ("done", "fail"):
            if st == "fail":
                self.cooldown[act.name] = ctx.now() + 30
            self.finish(ctx, ok=(st == "done"))
            self.npc.next_think = min(getattr(self.npc, "next_think", 0.0), ctx.now() + 0.3)   # decide what's next soon

    def to_json(self):
        return self.habits.to_json()
