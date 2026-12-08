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
        if threat and fear > 0.35:
            if fear > n.stats.get("courage", 0.5) * 0.9 or b.health() < 0.4:
                add(1.6 + fear, A.Flee, "I'm scared of %s" % ctx.name_of(threat), threat=threat)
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
        if shame_need > 0.25:
            add(1.4 + shame_need, A.Hide, "Everyone can see me like this!", reason="shame")
        if fear > 0.6 and not threat:
            add(0.9 + fear * 0.5, A.Hide, "I need to hide", reason="fear")
        drop = ctx.stuck_high(n)
        if drop:
            add(2.5, A.GetDown, "I'm stuck up here", drop=drop)
        noise = ctx.recent_noise(n)
        if noise and (n.tags.get("curious", 0) > 0.3 or n.profession == "guard" or ctx.hour() > 21) and fear < 0.5:
            add(0.6 + noise[1] * 0.5 + n.tags.get("curious", 0) * 0.2, A.Investigate, "What was that %s?" % noise[2], pos=noise[0])
        # --- body ---------------------------------------------------------
        sleepy = (1 - b.energy) ** 1.4 + (0.55 if sch["night"] else 0.0) * (1.2 - n.tags.get("impulsive", 0) * 0.3)
        bed = ctx.my_bed(n)
        if bed and sleepy > 0.3:
            add(sleepy, A.Sleep, "Time to sleep", anchor=bed)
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
                add(thirst, A.Eat, "I'm thirsty")
            else:
                src = ctx.find_water(n)
                if src:
                    add(thirst * 0.9, A.DrinkAt, "I need water", anchor=src)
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
        # --- dress --------------------------------------------------------
        outfit_need = ctx.outfit_mismatch(n, sch)
        if outfit_need:
            wd = ctx.my_wardrobe(n)
            if wd:
                add(outfit_need[0], A.ChangeClothes, outfit_need[2], anchor=wd, outfit=outfit_need[1])
        # --- social & leisure ----------------------------------------------
        social = (1 - m.needs["social"]) * (0.6 + n.tags.get("outgoing", 0) * 0.6 - n.tags.get("shy", 0) * 0.3)
        social += m.emotions.get("loneliness", 0) * 0.4 + m.emotions.get("sadness", 0) * 0.2
        if social > 0.15 and not sch["night"]:
            other = ctx.pick_social_target(n)
            if other:
                add(social, A.Socialize, "I'd like to talk to %s" % ctx.name_of(other), other=other)
        fun = (1 - m.needs["fun"]) * 0.7 + m.emotions.get("boredom", 0) * 0.5
        if fun > 0.15 and (sch["evening"] or not sch["working"]) and not sch["night"]:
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
            add(1.1, A.Follow, "I'm with %s" % ctx.name_of(follow), target=follow)
        trip = ctx.travel_wish(n)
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
        if cur is not None and not force:
            cur_score = next((c[0] for c in cands if c[1] is type(cur)), 0.0)
            if not cur.interruptible or best[0] < cur_score + 0.25 or type(cur) is best[1]:
                return cur
        for score, cls, reason, kw in cands[:4]:
            act = cls(**kw)
            if self.switch(act, ctx):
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
        self.start_state = self.snapshot_state()
        n.d["activity"] = act.label
        return True

    def finish(self, ctx, interrupted=False):
        n = self.npc
        act = self.current
        if act is None:
            return
        try:
            act.stop(n, ctx)
        except Exception:
            pass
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
            self.finish(ctx)

    def to_json(self):
        return self.habits.to_json()
