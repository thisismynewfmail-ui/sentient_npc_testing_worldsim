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

GROUPS = ["sleep", "eat", "drink", "hygiene", "work", "shop", "social", "leisure", "dress", "safety", "curiosity", "chores",
          "travel", "worship"]
GI = {g: i for i, g in enumerate(GROUPS)}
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
        # --- emergencies -------------------------------------------------
        fear = m.emotions.get("fear", 0.0)
        threat = ctx.threat_of(n)
        # survival needs that eventually outweigh fear and hiding
        dire = max(b.thirst - 0.6, b.hunger - 0.75, max(0.0, 36.0 - b.temp) * 0.5, 0.0)
        if threat and ctx.is_vermin(threat) and n.age >= 10 and b.health() > 0.5 \
                and fear < 0.75 + n.stats.get("courage", 0.5) * 0.4:
            # a rat or a scorpion is chased off with a boot, not fled from
            add(1.7, A.Fight, "Shoo! Get away!", target=threat)
        elif threat and fear > 0.35:
            if fear > n.stats.get("courage", 0.5) * 0.9 or b.health() < 0.4:
                add(1.6 + fear, A.Flee, "I'm scared of %s" % ctx.name_of(threat), threat=threat)
        # protectors: guards, soldiers, hunters - and brave armed folk - go after dangerous animals in town
        if n.age >= 16 and b.health() > 0.4 and (n.profession in ("guard", "soldier", "hunter")
                                                  or (n.stats.get("courage", 0.5) > 0.75 and ctx.armed(n))):
            beast = ctx.hostile_in_view(n, 26)
            if beast:
                add(1.8 if n.profession in ("guard", "soldier") else 1.5, A.Fight, "Get away from them!", target=beast)
        bleed = b.bleeding() if hasattr(b, "bleeding") else 0.0
        if bleed > 0.2:
            add(1.25 + min(1.0, bleed / 4.0), A.TreatWounds, "I'm bleeding", )
        anger = m.emotions.get("anger", 0.0)
        foe = ctx.grudge_target(n)
        if foe:
            dislike = -m.rel_of(foe)["like"]
            # an attack happens when dislike and anger together outweigh self-control
            drive = dislike * 0.6 + anger * 0.8 + n.tags.get("aggressive", 0) * 0.3
            brake = n.stats.get("self_control", 0.5) + n.values.get("violence", 0.2) * -0.3 + (0.25 if ctx.guards_near(n) else 0)
            w = self.moral("attack", foe, drive, brake, ctx)
            if w > 0:
                add(1.2 + w, A.Fight, "%s has pushed me too far" % ctx.name_of(foe), target=foe)
        shame_need = ctx.shame_pressure(n)
        if n.modesty_exposure() > 0.2 and ctx.pocket_clothes(n):
            add(2.6 + shame_need, A.PutOn, "I've got clothes right here")       # first things first
        if shame_need > 0.25 and not A.Hide.pressing(n, "shame", entering=True):
            # the colder, thirstier or hungrier they are, the less hiding matters next to seeing to that
            needy = max(0.0, getattr(b, "cold_stress", 0.0) - 0.45, b.thirst - 0.7, b.hunger - 0.8, (36.4 - b.temp) * 0.6)
            add(1.4 + shame_need - needy * 2.5, A.Hide, "Everyone can see me like this!", reason="shame")
        if fear > 0.6 and not threat:
            add(0.9 + fear * 0.5 - dire * 2.5, A.Hide, "I need to hide", reason="fear")
        drop = ctx.stuck_high(n)
        if drop:
            add(2.5, A.GetDown, "I'm stuck up here", drop=drop)
        # underdressed and minding it: they keep away from people (no company, chats, visits, outings or curiosity)
        exposed = n.modesty_exposure() > 0.25 and n.values.get("modesty", 0.5) > 0.25
        noise = None if exposed else ctx.recent_noise(n)
        if noise and n.profession in ("guard", "soldier") and noise[2] in ("scream", "fight", "gunshot", "shout") and fear < 0.8:
            add(1.45, A.Investigate, "Trouble - %s" % noise[2], pos=noise[0])      # guards run toward screams
        elif noise and (n.tags.get("curious", 0) > 0.3 or n.profession == "guard" or ctx.hour() > 21) and fear < 0.5:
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
            add(willing * 0.6 + (0.3 if n.profession in ("builder", "mason", "carpenter", "laborer") and sch["working"] else 0),
                A.Build, "The town needs hands on the new %s" % proj[1].get("kind", "building"), project=proj[1], town=proj[0])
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
        if emo.get("anger", 0) > 0.7 and not ctx.grudge_target(n):
            add((emo["anger"] - 0.55) * 1.2 * expressive, A.Emote, "I'm so angry I could scream", kind="rage",
                line=random.choice(["Argh!", "Unbelievable!", "I've had it!", None]))
        if emo.get("boredom", 0) > 0.75 and n.age < 25:
            add((emo["boredom"] - 0.6) * 0.8, A.Emote, "Ugh, so boring", kind="sulk")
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
        return out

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
