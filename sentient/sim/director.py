"""The world director: an unseen 'NPC' that runs the world's background story.

It drives the stock market's big swings, background world events, extreme
weather, the barony's demands, the villain's plots and the traitor in the
guard, the bank CEO's storyline, festivals, raids, plagues, and settlers who
re-found ruined towns (villages are born) - and writes everything into the
world's continuing history so NPCs can talk about it.
"""
import math
import random

from ..core.rng import hash64, clamp

EVENT_KINDS = ["festival", "raid", "plague", "boom", "crash", "storm", "demand", "plot", "settlers", "scandal", "caravan", "ceo"]


CARAVAN_RES = {"spices": "luxury", "furs": "cloth", "silk": "luxury", "coffee": "food", "gems": "luxury", "steel": "ore", "wine": "food",
               "grain": "food", "horses": "goods", "wool": "cloth", "honey": "food", "timber": "wood", "paper": "goods",
               "mushrooms": "food", "ivory": "luxury", "ice": "food", "stone": "stone", "iron": "ore", "glass": "goods", "cattle": "food",
               "hides": "cloth", "peat": "fuel", "herbs": "goods", "scrap": "ore", "salvage": "goods", "fish": "food", "salt": "food",
               "maple syrup": "food", "tea": "food", "amber": "luxury", "redwood": "wood", "resin": "goods", "cheese": "food",
               "copper": "ore", "clay": "stone", "whisky": "luxury", "pearls": "luxury", "coconuts": "food", "sulfur": "fuel",
               "obsidian": "stone", "bamboo": "wood", "machines": "goods", "electronics": "goods", "medicine": "goods",
               "noodles": "food", "jewelry": "luxury", "carpets": "luxury", "tools": "goods", "mead": "food", "dyes": "goods",
               "bread": "food", "ale": "food", "weapons": "goods", "relics": "luxury"}


class Director:
    def __init__(self, session):
        self.s = session
        self.rng = random.Random(hash64(session.seed, "director", int(session.clock.t)))
        self.timer = 0.0
        self.news = []
        self.active = []
        self.next_event_t = session.clock.t + 300
        self.stats = {k: 0 for k in EVENT_KINDS}

    def genesis(self):
        sc = self.s.meta.get("scenario") or {}
        if sc.get("baron"):
            self.post("The Barony of %s announces a new tithe on grain." % self._town_name(sc.get("barony")))
        if sc.get("ceo"):
            self.post("%s, chief executive of the largest bank in the realm, will speak at the exchange this month." %
                      self.s.npcs.index.get(sc["ceo"], {}).get("name", "A young banker"))

    def _town_name(self, tid):
        t = self.s.town_by_id.get(tid)
        return t["name"] if t else "the realm"

    def post(self, text, kind="news", town=None):
        item = {"t": self.s.clock.t, "day": self.s.clock.day, "text": text, "kind": kind, "town": town}
        self.news.append(item)
        if len(self.news) > 80:
            self.news = self.news[-80:]
        self.s.app.broadcast({"t": "news", "item": item})
        self.s.hist.log(self.s.clock.year, kind, text, towns=[town] if town else [], imp=1)

    def recent_news(self):
        return [n["text"] for n in self.news[-5:]]

    # ------------------------------------------------------------------
    def step(self, dt):
        self.timer += dt
        if self.timer < 10.0:
            return
        self.timer = 0.0
        s = self.s
        now = s.clock.t
        p = s.player
        for t in s.towns:
            if t.get("hidden") and not s.town_known(t) and math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]) < t["r"] * 1.15 + 16:
                s.discover_town(t, "you", "its halls lit with blue fire")
        for ev in list(self.active):
            if now >= ev["end"]:
                self._end(ev)
                self.active.remove(ev)
        if now >= self.next_event_t:
            self.next_event_t = now + self.rng.uniform(420, 1100)
            self._spawn_event()

    def spawn_raid(self, town, enemy=None):
        """A raid on a given town (explorers v2: a hostile people the town's explorers met - see sim/explorers.py)."""
        return self._spawn_event("raid", town=town, enemy=enemy)

    def _spawn_event(self, force=None, town=None, enemy=None):
        s = self.s
        rng = self.rng
        living = [t for t in s.towns if not t["destroyed"] and s.town_known(t)]
        if not living:
            return
        p = s.player
        near = sorted(living, key=lambda t: math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]))[:6]
        weights = {"festival": 3, "raid": 1.2, "plague": 0.6, "boom": 1.2, "crash": 0.8, "storm": 1.2, "demand": 1.5, "plot": 1.0,
                   "settlers": 0.8, "scandal": 1.0, "caravan": 2.0, "ceo": 0.8}
        kind = force if force in weights else rng.choices(list(weights), list(weights.values()))[0]
        t = town if town is not None else rng.choice(near)
        sc = s.meta.get("scenario") or {}
        idx = s.npcs.index
        if kind == "festival":
            self.post("%s celebrates the %s festival tonight - music and drink in the square!" % (t["name"], rng.choice(["Harvest", "Lantern", "Founders'", "Midsummer", "Gear", "First Frost"])), "festival", t["id"])
            s.npcs.swarm.deposit(t["id"], (t["x"], 64, t["z"]), "gather", 5.0)
            self.active.append({"kind": kind, "town": t["id"], "end": s.clock.t + 600})
        elif kind == "raid":
            enemy = enemy or rng.choice(["ashen raiders", "bandits from the hills", "deserters", "a warband from %s" % rng.choice([c["name"] for c in s.hist.civs if not c.get("hidden")] or ["the east"])])
            self.post("Warning: %s have been sighted near %s!" % (enemy, t["name"]), "raid", t["id"])
            if math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]) < 160:
                for _ in range(rng.randint(3, 6)):
                    ang = rng.random() * math.tau
                    x, z = t["x"] + math.cos(ang) * t["r"] * 0.9, t["z"] + math.sin(ang) * t["r"] * 0.9
                    y = s.world.surface_y(int(x), int(z))
                    if y and y != 255:
                        s.creatures.add(rng.choice(["night_stalker", "rad_hound"]) if "ashen" in enemy else "rad_hound", (x, y + 1, z))
            st = s.townreg.state.get(t["id"])
            if st:
                st["unrest"] = clamp(st.get("unrest", 0) + 0.2)
            s.economy.shock(town=t["id"], amount=-0.6)
        elif kind == "plague":
            name = rng.choice(["the Grey Cough", "Rust Lung", "Marsh Fever", "the Sweating Sickness"])
            self.post("%s spreads through %s. The clinic is overwhelmed." % (name, t["name"]), "plague", t["id"])
            for nid in s.npcs.by_town.get(t["id"], []):
                n = s.npcs.active.get(nid)
                if n and rng.random() < 0.25:
                    n.body.toxin += 0.25
                    n.body.toxin_kind = name
                    n.mind.feel("fear", 0.3, None, "%s is going around" % name, None, s.clock.t)
            s.economy.shock(sector="food", amount=-0.3)
        elif kind == "boom":
            sector = rng.choice(["metal", "textile", "finance", "trade", "luxury", "industry", "arms", "food"])
            self.post("Trade is booming: %s shares soar on strong demand." % sector, "market")
            s.economy.shock(sector=sector, amount=0.9, text="Boom in %s" % sector)
        elif kind == "crash":
            sector = rng.choice(["finance", "trade", "industry", "luxury"])
            self.post("Panic on the exchange! %s stocks tumble." % sector.title(), "market")
            s.economy.shock(sector=sector, amount=-1.0, text="Crash in %s" % sector)
        elif kind == "storm":
            k = "blizzard" if s.clock.season == "winter" else "storm"
            self.post("A great %s is rolling in over %s." % (k, t["name"]), "weather", t["id"])
            s.weather.override = {"kind": k, "until": s.clock.t + rng.uniform(300, 700)}
        elif kind == "demand" and sc.get("baron"):
            baron = idx.get(sc["baron"], {})
            res = rng.choice(["food", "wood", "stone", "ore", "cloth"])
            amt = rng.randint(40, 120)
            self.post("%s demands %d units of %s from %s by month's end. The people grumble." % (baron.get("name", "The Baron"), amt, res,
                                                                                                 self._town_name(sc.get("barony"))), "demand", sc.get("barony"))
            st = s.townreg.state.get(sc.get("barony"))
            if st:
                st.setdefault("demands", []).append({"res": res, "amount": amt, "due": s.clock.t + s.clock.months_to_seconds(1)})
                st["unrest"] = clamp(st.get("unrest", 0) + 0.08)
        elif kind == "plot" and sc.get("villain"):
            v = idx.get(sc["villain"], {})
            tr = idx.get(sc.get("traitor"), {})
            stage = s.meta.setdefault("plot_stage", 0)
            lines = ["Rumours say %s has been meeting guards in secret." % v.get("name", "a noble"),
                     "Coin changes hands in the barracks at night. %s seems to have new boots." % tr.get("first", "A guard"),
                     "%s whispers that the Baron has grown weak." % v.get("name", "Someone"),
                     "A letter sealed with %s's ring was found in the tavern." % v.get("first", "a stranger")]
            self.post(lines[stage % len(lines)], "plot", sc.get("barony"))
            s.meta["plot_stage"] = stage + 1
        elif kind == "settlers":
            ruins = [x for x in s.towns if x["destroyed"] and not x.get("precursor") and not x.get("hidden")] or \
                    [x for x in s.towns if x["destroyed"] and not x.get("hidden")]
            if ruins:
                r = min(ruins, key=lambda x: math.hypot(x["x"] - p.pos[0], x["z"] - p.pos[2]) + rng.random() * 300)
                src = max(living, key=lambda x: len(s.npcs.by_town.get(x["id"], [])))
                r["destroyed"] = False
                r["type"] = "hamlet"
                r["refounded"] = s.clock.year
                r["civ"] = src.get("civ")
                r["culture"] = src.get("culture")
                movers = [nid for nid in s.npcs.by_town.get(src["id"], []) if idx.get(nid, {}).get("alive") and not idx[nid].get("home")
                          and idx[nid].get("age", 0) >= 18][:4]
                if not movers:
                    movers = [nid for nid in s.npcs.by_town.get(src["id"], []) if idx.get(nid, {}).get("alive") and idx[nid].get("age", 0) >= 20
                              and nid not in s.npcs.active][:3]
                for nid in movers:
                    sm = idx[nid]
                    s.npcs.by_town[src["id"]].remove(nid)
                    s.npcs.by_town.setdefault(r["id"], []).append(nid)
                    sm["town"] = r["id"]
                    sm["home"] = None
                st = s.townreg.state.get(r["id"])
                if st is not None:
                    st["dev"] = st.get("dev", 0) + 200
                    st["homeless"] = len(movers)
                self.post("Settlers from %s have set out to rebuild the ruins of %s." % (src["name"], r["name"]), "settlers", r["id"])
        elif kind == "scandal":
            comps = s.economy.companies
            if comps:
                c = rng.choice(comps)
                self.post("Scandal at %s: the books don't add up." % c["name"], "market")
                s.economy.shock(town=c["town"], amount=-0.5)
                c["sent"] -= 1.0
        elif kind == "caravan":
            a, b = rng.sample(living, 2) if len(living) > 1 else (t, t)
            good = rng.choice(["spices", "furs", "silk", "coffee", "gems", "steel", "wine"])
            routes = [rt for rt in (getattr(s.hist, "trade_routes", None) or [])
                      if not s.town_by_id[rt["a"]]["destroyed"] and not s.town_by_id[rt["b"]]["destroyed"]]
            if routes:
                # generation 2: caravans travel the realm's trade routes with the goods of their lands
                rt = rng.choice(routes)
                fwd = rng.random() < 0.5
                a, b = (s.town_by_id[rt["a"]], s.town_by_id[rt["b"]]) if fwd else (s.town_by_id[rt["b"]], s.town_by_id[rt["a"]])
                good = rng.choice(rt["goods_ab"] if fwd else rt["goods_ba"]) or good
            self.post("A caravan carrying %s left %s for %s." % (good, a["name"], b["name"]), "trade", a["id"])
            sa, sb = s.townreg.state.get(a["id"]), s.townreg.state.get(b["id"])
            if sa and sb:
                res = CARAVAN_RES.get(good, "goods")
                amt = min(sa["stock"].get(res, 0) * 0.2, 30)
                sa["stock"][res] = sa["stock"].get(res, 0) - amt
                sb["stock"][res] = sb["stock"].get(res, 0) + amt
                sa["treasury"] += amt * 3
                sb["treasury"] -= amt * 3
        elif kind == "ceo" and sc.get("ceo"):
            ceo = idx.get(sc["ceo"], {})
            lines = ["%s announces a merger that could reshape the exchange." % ceo.get("name", "The CEO"),
                     "%s was seen leaving the opera alone again." % ceo.get("name", "The CEO"),
                     "%s's bank posts record profits; critics cry foul." % ceo.get("first", "The CEO"),
                     "%s is said to be looking for someone they can trust." % ceo.get("first", "The CEO")]
            self.post(rng.choice(lines), "ceo")
            s.economy.shock(sector="finance", amount=rng.choice([-0.4, 0.6]))
        self.stats[kind] = self.stats.get(kind, 0) + 1

    def _end(self, ev):
        if ev["kind"] == "festival":
            self.post("The festival in %s winds down. A good time was had by most." % self._town_name(ev["town"]), "festival", ev["town"])

    def http_get(self, path, q):
        if path == "news":
            return 200, {"news": self.news[-40:], "stats": self.stats, "active": self.active}, "json"
        return None

    def on_join(self, conn):
        self.s.send(conn, {"t": "news_all", "news": self.news[-20:]})
