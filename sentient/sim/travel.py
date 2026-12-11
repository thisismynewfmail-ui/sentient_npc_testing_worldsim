"""Fast travel between the towns the player has been to - and the time the journey takes.

Visited towns.  A town is visited once the player has been inside it (TownRegistry.town_at); the set is kept with the
player (player.json "visited").  Hidden towns count only once they are discovered (Session.town_known).  A save from
before fast travel starts with the start town, the town the player stands in, their home's town and their bed's.

The journey (plan).  The way is planned over the world map as any long journey is (ai/routes.py: roads and bridges
preferred, rivers forded only where calm, lakes and the sea walked round; a stretch no road can cross is crossed by
boat).  Its walking time is routes.walk_time at your own sustained pace on foot - WALK, about seven tenths of the
4.3 blocks a second you walk in the world (the ground, the climbs and the way through towns cost the rest), so a
journey never takes longer than walking it yourself would; an expedition (explorers.WALK) is slower, laden and
scouting as it goes.  The slowest companion sets the pace (the old, children, someone dragged on a chain, the
exhausted), and a mount of your own carries you RIDE_K times faster when nobody walks beside you.  The days are laid
out as an expedition lays them out (schedule): a short rest every REST_EVERY of walking, a camp from dusk to dawn -
unless the rest of the way is shorter than PRESS_ON, when they press on in the dark.  The clock moves on by exactly
that time.

Refusals: dead, asleep or seated, swimming, in mid-air or on a ladder, a dangerous animal close by, someone (a guard)
coming after you or a guard watching you with a fine unpaid, bleeding, shut in with no way out on foot (held), a
journey you would not survive with what you carry, a town you have not been to, the town you are in.

On the road.  While the player travels the world waits: Session._tick hands every tick to transit_step, which works
through the journey a slice at a time within TICK_BUDGET, so the game thread never stalls:

  1. Departure (at once): everyone left behind goes back to their life in the background (NPCManager.release),
     expeditions in the world go back to their abstract journey (Explorers._dematerialize), the wild animals about
     fold away (CreatureManager._fold) - all stamped with the hour of departure.  The party (but not those told to
     wait, who wait - and live through the hours where they stand), the person on the collar chain and following pets
     come along.  The destination's chunks are asked for.
  2. The road: the clock runs from departure to arrival in slices (SLICE game seconds, at most MAX_SLICES); each slice
     the weather lives through it (Weather.update: air masses, fronts, rain and snow, snow lying and melting, the
     ground drying, frost) and so do the travellers' bodies (Body.tick in BODY_STEP steps, by what the schedule has
     them doing: walking, resting, camping asleep by a fire, on a boat - in the weather where they are on the route).
     They eat and drink from their packs when hungry or thirsty; a companion's needs and feelings move on too.
  3. The world: every town's development and its next building project, the markets (trading sessions, dividends for
     every midnight passed, shops restocked), items on the ground age, crops and saplings grow, the wild regions breed
     and turn with the seasons, and every expedition out of the world walks its route to the hour of arrival
     (Explorers._advance_bg).
  4. The people where you arrive: the towns about the destination are caught up by the background simulation
     (NPCManager.bg_dispatch, BG_SPAN at a time) before anyone there is woken; the rest catch up as they always do.
  5. Arrival: beside your bed if your respawn point is in that town (at your waypoint if that is where you respawn),
     else in the town's centre - the seat of the realm in a capital, else the square, the market hall, the town hall
     or the temple - on a standable outdoor cell (never in a wall, in water or in the air) once the chunks there are
     generated.  The browser is moved ('correct') and its clock, sky and season set at once ('hud').

A save on the road finishes the journey first (finish_now).

Creative mode (F4) sees everything and may go anywhere on the map: every town (visited or not, the hidden peoples' too),
every site of the lost age, every party of explorers away from home and the map marker (destination: a town id,
"site:<id>", "exp:<id>" or "marker").  The journey takes its time as in survival - the world lives through it - unless
"arrive at once" is chosen (instant: no time passes).  The survival refusals that mean nothing there (food, the forecast,
bleeding, danger, swimming, being shut in) are skipped; the physical ones stay (already there, already on the road,
seated, nowhere to stand).  Out in the open country the player is set down on the ground itself (_wild_spot: natural
ground or a road, open to the sky or the trees, never on a roof, a tree, in water or a pit) beside the site, the marker,
or the party of explorers - who are brought into the world where they are by the hour of arrival, their camp with them
if they are camping (Explorers.materialize), and go on with their journey.

What is on your map (outside creative mode): the towns you have been inside (visited) and those you have come within
sight of (SIGHT_TOWN beyond their edge; player.json "discovered"), the hidden peoples' towns once anyone has found them,
the sites of the lost age once explorers have found them or you have come upon one yourself (within SIGHT_SITE; player.json
"found_sites") - and every party of explorers away from home.  discovered() is the towns; a town or site found for the
first time is announced ("discovery") and the map, if it is open, is told ("map_found").  A save from before has only
its visited towns to start with (and what is in sight of you, quietly).

The map's address book (player.json "bookmarks", newest first, at most BOOKMARKS_MAX): {"t": "map_bookmark", "add": <a
town id | "site:<id>" | "marker">, "name": ...} bookmarks a place on your map (creative mode: anywhere) - its name and
place taken from the world, never from the message; the marker is kept as a spot of its own ("spot:<x>,<z>", named as the
message says or "Marked spot") - and {"t": "map_bookmark", "remove": <id>} takes one away; every client hears
{"t": "bookmarks", "list"}; the book comes back on joining (map_state) and with GET /api/travel.

The map's view (zoom and centre) and the map marker (a right-click on the map) are kept with the player (player.json
"map_view", "marker"): {"t": "map_view", "cx", "cz", "scale"}, {"t": "map_marker", "x", "z"} / {"t": "map_marker",
"clear": true}; both come back on joining ("map_state").

Explorers on the map: explorers_away() (GET /api/explorers/away) lists every party away from its home town - in the
world near the player or walking its route abstractly far away - with where it is, who leads it, what it is doing and
where it is headed (the map polls it while open).
"""
import json
import math
import time

from ..core import errors
from ..world import blocks as B
from ..world import fauna as FA
from ..world.chunk import H
from ..items import items as I
from ..items import clothing as C
from ..items.inventory import Inventory
from ..ai import nav
from ..ai import routes as R
from ..ai import situation as SIT
from ..life.body import Body
from ..life.npc import YEAR
from . import explorers as XP
from .clock import Clock, DAY_SECONDS
from .player import clean_map_view, clean_marker, bookmark_name, BOOKMARKS_MAX

GAME_HOUR = 50.0
WALK = 3.0                     # blocks per game second over open grassland: your sustained pace on foot (you walk 4.3)
RIDE_K = 2.3                   # on a mount of your own
FERRY = 2.2                    # blocks per game second by boat, where no way over land goes on
FERRY_WAIT = 0.75 * GAME_HOUR  # finding a boat
GAP_WALK = 24.0                # a gap this small at the end of a route is simply walked
DETOUR = 1.2                   # without a planned route (an old world): the way is this much longer than the straight line
REST_EVERY, REST_FOR = XP.REST_EVERY, XP.REST_FOR
DUSK, DAWN = XP.DUSK, XP.DAWN
PRESS_ON = 2.0 * GAME_HOUR     # this little of the way left after dark: they press on instead of camping
SLICE = 60.0                   # game seconds of the road worked through at a time (weather and bodies)
MAX_SLICES = 120
BODY_STEP = 10.0               # game seconds per body step on the road
EXERTION = {"walk": 0.35, "boat": 0.05, "rest": 0.0, "camp": 0.0, "wait": 0.05}
MARKET_STEPS = 48              # trading sessions run at most for one journey (one every 15 s of play otherwise)
TICK_BUDGET = 0.025            # seconds of a tick the journey may use
ROAD_REAL = (1.5, 4.0)         # real seconds the road takes at least / at most (it can be watched on the way)
WEATHER_BUDGET = 2.0           # real seconds the weather's catch-up may take in all (a vast world's weather updates in longer steps)
ARRIVE_R = 2                   # chunks around the arrival point generated before the player is placed
CHUNK_WAIT = 25.0              # real seconds to wait for them, at most
PEOPLE_WAIT = 15.0             # ... and for the towns there to be caught up
SEAT_KINDS = ("palace", "longhall")
CENTRE_KINDS = ("market_hall", "townhall", "temple", "cathedral", "shrine", "pagoda", "guildhall", "tavern")
OPEN_KINDS = {"plaza": 0.0, "garden": 1.0, "graveyard": 3.0, "field": 3.0, "camp": 1.0}
GROUND_SHAPES = ("cube", "slab", "farmland", "stairs")      # what a person can arrive standing on
OFF_STREET = 10.0              # (arrival) standing on the land over a buried street scores this much worse than the street
COVERED = 5.0                  # (arrival) something built overhead (eaves, an arch, a balcony): this much worse than open sky
WALK_CHECKS = 8                # (arrival) best candidates checked for a way out on foot
TRANSIT_OK = ("join", "close", "party_view", "travel", "ping", "map_view", "map_marker", "map_bookmark")
NEAR = {"site": 32.0, "exp": 40.0, "marker": 10.0}   # (creative) this close to a place already: you are there
SIGHT_TOWN = 80.0              # blocks beyond a town's edge from which you see it: it goes on your map (visited or not)
SIGHT_SITE = 48.0              # blocks from a site of the lost age at which you have come upon it: on your map too
WILD_R = 30                    # (arrival out in the open) the farthest from the spot a place to stand is looked for
SHORE_R = 96                   # (the map marker out on the water) the nearest land within this many blocks will do
KIND_WORD = {"expedition": "expedition", "outing": "outing", "work": "work party"}
LAVA = B.bid("lava")
DOING = {"walk": "On the road", "rest": "Resting by the wayside", "camp": "Camping for the night", "boat": "On a boat across the water",
         "wait": "Waiting"}


def hour_at(t):
    return ((t / DAY_SECONDS + 0.25) % 1.0) * 24.0


def next_hour(t, hour):
    """The next clock time after t when it is this hour."""
    day = math.floor(t / DAY_SECONDS + 0.25)
    c = ((day + hour / 24.0) - 0.25) * DAY_SECONDS
    while c <= t + 1e-6:
        c += DAY_SECONDS
    return c


def schedule(t0, walk_s, boat_s=0.0):
    """Lay out a journey of walk_s game seconds of walking (and boat_s on a boat at the end) from clock time t0 the way
    an expedition lays out its days: walk, a short rest every REST_EVERY, camp from dusk to dawn - unless less than
    PRESS_ON of the way is left.  Returns {"segs": [[kind, from, to], ...], "end", "dur", "nights", "rests", ...}."""
    segs = []
    t = float(t0)
    left = max(0.0, float(walk_s))
    since = 0.0
    nights = rests = 0
    for _ in range(100000):
        if left <= 1e-6:
            break
        h = hour_at(t)
        dark = h >= DUSK - 1e-3 or h < DAWN - 1e-3          # (a camp that ended at dawn has ended, rounding or not)
        if dark and left > PRESS_ON:
            end = next_hour(t, DAWN)
            if end - t > 0.5 * GAME_HOUR:                    # (in the last half hour before dawn they set off in the twilight)
                segs.append(["camp", t, end])
                t, since = end, 0.0
                nights += 1
                continue
        step = min(left, REST_EVERY - since)
        if not dark:
            to_dusk = next_hour(t, DUSK) - t
            if to_dusk < step and left - to_dusk > PRESS_ON:
                step = to_dusk
        if step <= 1e-6:
            step = min(left, 1.0)
        segs.append(["walk", t, t + step])
        t += step
        left -= step
        since += step
        if left > 1e-6 and since >= REST_EVERY - 1e-6:
            segs.append(["rest", t, t + REST_FOR])
            t += REST_FOR
            since = 0.0
            rests += 1
    if boat_s > 0:
        segs.append(["boat", t, t + float(boat_s)])
        t += float(boat_s)
    return {"segs": segs, "t0": float(t0), "end": t, "dur": t - float(t0), "nights": nights, "rests": rests,
            "walk": float(walk_s), "boat": float(boat_s)}


def seg_at(sch, t):
    """What the schedule has the travellers doing at clock time t."""
    for kind, a, b in sch["segs"]:
        if a <= t < b:
            return kind
    return sch["segs"][-1][0] if sch["segs"] else "walk"


def walked_by(sch, t):
    """Game seconds of walking done by clock time t."""
    w = 0.0
    for kind, a, b in sch["segs"]:
        if kind == "walk" and a < t:
            w += min(b, t) - a
    return w


def fmt_duration(s):
    """'40 min', '3 h 20 min', '1 day 4 h' (game time)."""
    m = int(round(max(0.0, s) / GAME_HOUR * 60.0))
    d, m = divmod(m, 24 * 60)
    h, m = divmod(m, 60)
    if d:
        return "%d day%s%s" % (d, "" if d == 1 else "s", (" %d h" % h) if h else "")
    if h:
        return "%d h%s" % (h, (" %d min" % m) if m else "")
    return "%d min" % max(1, m)


def site_name(q):
    """A site of the lost age by the name the chronicle gives it ('the Circle of Vaeloreth'), or by what it is."""
    return q.get("name") or "an old %s" % str(q.get("kind") or "site").replace("_", " ")


TOWN_WORD = {"hamlet": "a hamlet", "village": "a village", "town": "a town", "city": "a city", "metropolis": "a great city",
             "fortress": "a fortress", "monastery": "a monastery", "mining": "a mining town", "fishing": "a fishing town",
             "farm": "a farm town", "industrial": "an industrial town", "camp": "a camp"}


def _a_town(t):
    """What a settlement is, in a few words: 'a fishing town', 'the ruins of a village'."""
    w = TOWN_WORD.get(t.get("type"), "a town")
    return "the ruins of " + w if t.get("destroyed") else w


class Traveller:
    """One body on the road (the player, a companion, someone waiting where they were left) and the pack it eats from."""

    def __init__(self, kind, body, inv, outfit, name, npc=None, waits=False, share=None, wallet=0.0):
        self.kind = kind                  # "player" / "npc"
        self.body = body
        self.inv = inv
        self.outfit = outfit or {}
        self.name = name
        self.npc = npc
        self.waits = waits                # stays where they were told to wait (no walking)
        self.share = share                # a fellow traveller whose pack they may share when their own is empty (the player's)
        self.wallet = wallet              # (those waiting in a town buy their meals)
        self.ate = 0
        self.drank = 0
        self.streams = 0                  # drinks at streams and wells on the way
        self.shared = 0                   # meals and drinks from someone else's pack
        self.gave = 0                     # ... from this one's pack to others
        self.bought = 0.0
        self.gh = 0.0                     # game hours lived since their needs were last moved on
        self.bedroll = bool(inv and any(s and s.get("k") == "b:bedroll" for s in inv.slots))


def _meal_ok(it):
    from .npcs import is_meal
    return bool(it) and not it.get("fav") and is_meal(it)


def _drink_ok(it):
    from .npcs import is_drink
    return bool(it) and not it.get("fav") and is_drink(it)


def _take(b, inv, meal):
    """Eat (meal) or drink the best thing for it in a pack - never a favourite, nothing raw or spoiled.  True if done."""
    if inv is None:
        return False
    ok, key = (_meal_ok, "nutrition") if meal else (_drink_ok, "hydration")
    best = None
    for i, s in enumerate(inv.slots):
        if ok(s):
            f = (I.get(s["k"]) or {}).get("food") or {}
            v = f.get(key, 0)
            if best is None or v > best[0]:
                best = (v, i)
    if best is None:
        return False
    it = inv.take_slot(best[1], 1)
    food = (I.get(it["k"]) or {}).get("food") if it else None
    if not food:
        return False
    b.consume(food)
    return True


def eat_from_pack(tr, water=False):
    """Hungry or thirsty on the road: a stream or a town's well on the way first (water=True: there is one), then the
    traveller's own pack, then - a friend on the road with you - the player's pack when theirs is empty and it is
    getting serious."""
    b = tr.body
    if not b.alive:
        return
    if b.thirst > 0.4 and water:
        b.thirst = max(0.0, b.thirst - 0.5)
        tr.streams += 1
    if b.hunger > 0.45 and _take(b, tr.inv, True):
        tr.ate += 1
    if b.thirst > 0.4 and _take(b, tr.inv, False):
        tr.drank += 1
    sh = tr.share
    if sh is not None:
        if b.hunger > 0.6 and _take(b, sh.inv, True):
            tr.shared += 1
            sh.gave += 1
        if b.thirst > 0.6 and _take(b, sh.inv, False):
            tr.shared += 1
            sh.gave += 1


def copy_body(body):
    return Body.from_json(json.loads(json.dumps(body.to_json())))


def copy_inv(inv):
    return Inventory.from_json(json.loads(json.dumps(inv.to_json()))) if inv is not None else None


# ---------------------------------------------------------------------------
class Travel:
    def __init__(self, session):
        self.s = session
        self.job = None              # the journey under way (the world waits while it lasts)
        self.timer = 0.0
        self._plans = {}             # town id -> town plan (for its streets)
        self.last = None             # the last journey made: {"to", "t0", "t1", "dur", "pos", "where", ...}
        self.stats = {"journeys": 0, "refused": 0, "last_ms": 0.0}

    # ================================================================== visited towns
    def visited(self):
        p = self.s.player
        if p.visited is None:
            self._init_visited()
        return set(p.visited)

    def _init_visited(self):
        """A world from before fast travel (or a brand new one): the start town, where the player stands, their home's
        town and their bed's town count as visited."""
        s = self.s
        p = s.player
        out = []
        tid = s.meta.get("start_town")
        if not tid and s.meta.get("player_town"):
            tid = next((t["id"] for t in s.towns if t["name"] == s.meta["player_town"]), None)
        cand = [s.town_by_id.get(tid)] if tid else []
        cand.append(s.townreg.town_at(p.pos[0], p.pos[2]))
        if p.home and ":" in str(p.home):
            cand.append(s.town_by_id.get(str(p.home).split(":")[0]))
        if p.spawn:
            cand.append(s.townreg.town_at(p.spawn[0], p.spawn[2]))
        for t in cand:
            if t is not None and s.town_known(t) and t["id"] not in out:
                out.append(t["id"])
        p.visited = out

    def mark_visited(self, t, quiet=False):
        p = self.s.player
        v = self.visited()
        if t is None or t["id"] in v or not self.s.town_known(t):
            return False
        p.visited.append(t["id"])
        if not quiet:
            self.s.notify("town", "%s is on your map: you can travel back here from the map (%s)." % (t["name"], self._key("map", "M")))
        return True

    def _key(self, action, default):
        keys = (self.s.app.settings.get("controls", {}).get("keys", {}) or {})
        k = ((keys.get(action) or [default])[0]) or default
        return str(k).replace("Key", "")

    def step(self, dt):
        self.timer += dt
        if self.timer < 1.0:
            return
        self.timer = 0.0
        p = self.s.player
        if p.visited is None:
            self._init_visited()
        if not p.body.alive:
            return
        t = self.s.townreg.town_at(p.pos[0], p.pos[2])
        if t is not None and t["id"] not in p.visited:
            self.mark_visited(t)
        self.look_about()

    # ================================================================== what is on your map
    def discovered(self):
        """The ids of the towns on the player's map: those they have been inside or come within sight of, and the hidden
        peoples' towns once anyone has found them (they are in the news, and on every map)."""
        s = self.s
        p = s.player
        out = set(self.visited())
        if p.discovered is not None:
            out.update(p.discovered)
        for t in s.towns:
            if t.get("hidden") and s.town_known(t):
                out.add(t["id"])
        return out

    def found_sites(self):
        """The sites of the lost age on the player's map: "site:<id>" - found by explorers (and told of), or come upon by the
        player."""
        p = self.s.player
        return self._known_sites() | set(p.found_sites or [])

    def look_about(self):
        """The towns in sight and the sites close by go on the player's map (once each, announced).  A save from before has
        only its visited towns: the first look about after it is made quietly."""
        s = self.s
        p = s.player
        quiet = p.discovered is None or p.found_sites is None
        if p.discovered is None:
            p.discovered = list(self.visited())
        if p.found_sites is None:
            p.found_sites = []
        x, z = p.pos[0], p.pos[2]
        seen = set(p.discovered) | set(p.visited or [])
        new = []
        for t in s.towns:
            if t["id"] in seen or not s.town_known(t):
                continue
            if math.hypot(t["x"] - x, t["z"] - z) < t["r"] + SIGHT_TOWN:
                p.discovered.append(t["id"])
                new.append(t)
                # (a hidden town you find is in the news already: Session.discover_town)
                if not quiet and not t.get("hidden"):
                    s.notify("discovery", "You can see %s from here, %s: it is on your map now." % (t["name"], _a_town(t)))
        have = set(p.found_sites) | self._known_sites()
        for q in getattr(s.wm, "pois", None) or []:
            k = "site:" + str(q.get("id"))
            if k in have or math.hypot(q["x"] - x, q["z"] - z) >= SIGHT_SITE:
                continue
            p.found_sites.append(k)
            new.append(q)
            if not quiet:
                s.notify("discovery", "You have come upon %s, a site of the lost age: it is on your map now." % site_name(q))
        if new:
            s.app.broadcast({"t": "map_found"})
        return new

    def save(self):
        pass                                   # (the visited set is saved with the player; a journey is finished before any save)

    def restore(self):
        self.job = None

    def on_join(self, conn):
        p = self.s.player
        self.s.send(conn, {"t": "map_state", "view": p.map_view, "marker": p.marker, "bookmarks": p.bookmarks or []})
        if self.job is not None:
            self.s.send(conn, dict(self.job["depart_msg"]))

    # ================================================================== destinations
    def creative(self):
        return self.s.player.gamemode == "creative"

    def destination(self, to):
        """What a travel id names: a town ("t12"), a site of the lost age ("site:a3"), a party of explorers away from home
        ("exp:e5") or the map marker ("marker") - {"kind", "id", "name", "x", "y", "z", ...} - or None.  Survival knows
        only the towns it has heard of; creative mode sees everything, the hidden peoples' towns too."""
        s = self.s
        to = str(to or "")
        if to.startswith("site:"):
            for q in getattr(s.wm, "pois", None) or []:
                if "site:" + str(q.get("id")) == to:
                    return {"kind": "site", "id": to, "name": site_name(q), "x": q["x"] + 0.5, "z": q["z"] + 0.5,
                            "y": int(q.get("y", 64)) + 1, "site": q}
            return None
        if to.startswith("exp:"):
            X = getattr(s, "explorers", None)
            ex = X.exps.get(to[4:]) if X is not None and X.enabled else None
            if ex is None or not ex.get("away") or ex.get("state") not in XP.AWAY:
                return None
            pos = self._exp_pos(ex)
            if not pos:
                return None
            return {"kind": "exp", "id": to, "name": self._exp_words(ex), "x": pos[0], "z": pos[2], "y": pos[1], "ex": ex}
        if to == "marker":
            mk = s.player.marker
            if not mk:
                return None
            return {"kind": "marker", "id": "marker", "name": "your marker", "x": mk["x"], "z": mk["z"], "y": mk.get("y")}
        t = s.town_by_id.get(to)
        if t is None or not (s.town_known(t) or self.creative()):
            return None
        return {"kind": "town", "id": t["id"], "name": t["name"], "x": t["x"], "z": t["z"], "y": int(t.get("h", 64) or 64) + 1, "town": t}

    def _exp_pos(self, ex):
        """Where a party of explorers is: the leader's own place while they are in the world, else their journey's."""
        if ex.get("active"):
            ln = self.s.npcs.active.get(ex.get("leader"))
            if ln is not None:
                return list(ln.pos)
        pos = ex.get("pos")
        return list(pos) if pos else None

    def _exp_words(self, ex):
        X = self.s.explorers
        return "%s's %s" % (X.name_of(ex.get("leader")), KIND_WORD.get(ex.get("kind"), "expedition"))

    def _map_ground(self, x, z):
        """Where one would stand at (x, z) by the world map alone: the top of the ground (or of the water)."""
        try:
            return int(math.floor(R.landmap(self.s.wm).surface(x, z)))
        except Exception:
            try:
                return int(self.s.wm.column(int(x), int(z))[0]) + 1
            except Exception:
                return 65

    def _shore(self, x, z):
        """(x, z) if it is dry land by the world map, else the nearest land within SHORE_R of it, else None."""
        try:
            lm = R.landmap(self.s.wm)
            if not lm.is_water(x, z):
                return x, z
            size = self.s.wm.size
            for r in range(8, SHORE_R + 1, 8):
                n = max(8, int(2 * math.pi * r / 8))
                for i in range(n):
                    a = 2 * math.pi * i / n
                    qx, qz = x + math.cos(a) * r, z + math.sin(a) * r
                    if 8 < qx < size - 8 and 8 < qz < size - 8 and not lm.is_water(qx, qz):
                        return round(qx, 1), round(qz, 1)
            return None
        except Exception:
            return x, z

    def _wild_target(self, dest):
        """Where a journey out into the open country ends: beside a site of the lost age, with a party of explorers
        (wherever they are by the hour of arrival: _retarget), or at the map marker - on the nearest shore if it is out
        on the water.  A point to search from for a place to stand (_wild_spot), not yet checked."""
        kind = dest["kind"]
        x, z = dest["x"], dest["z"]
        y = dest.get("y")
        tg = {"kind": kind, "x": x, "y": y if y is not None else self._map_ground(x, z), "z": z, "face": [x, z]}
        if kind == "site":
            tg["label"] = "at %s" % dest["name"]
        elif kind == "exp":
            tg["label"] = "with %s" % dest["name"]
            tg["exp"] = dest["ex"]["id"]
        else:
            tg["label"] = "at your marker"
            shore = self._shore(x, z)
            if shore is None:
                tg["water"] = True
            elif shore != (x, z):
                tg.update(x=shore[0], z=shore[1], y=self._map_ground(shore[0], shore[1]), label="on the shore nearest your marker")
        return tg

    def _known_sites(self):
        """The keys ("site:<id>") of the sites of the lost age that anyone has found and told of."""
        X = getattr(self.s, "explorers", None)
        out = set()
        if X is not None and X.enabled:
            for g in X.guilds.values():
                for k in (g.get("known") or {}):
                    if str(k).startswith("site:"):
                        out.add(k)
        return out

    def places(self):
        """What the map shows besides the towns it knows: the sites of the lost age that have been found (every one of
        them in creative mode) and, in creative mode, the hidden peoples' towns nobody has found yet."""
        s = self.s
        cr = self.creative()
        known = self.found_sites()
        out = []
        for q in getattr(s.wm, "pois", None) or []:
            k = "site:" + str(q.get("id"))
            found = k in known or bool(q.get("found") or q.get("discovered"))
            if cr or found:
                out.append({"id": k, "kind": "site", "site": q.get("kind"), "name": site_name(q), "x": q["x"], "z": q["z"],
                            "found": found, "builder": q.get("builder")})
        if cr:
            for t in s.towns:
                if not s.town_known(t):
                    out.append({"id": t["id"], "kind": "town", "name": t["name"], "x": t["x"], "z": t["z"], "r": t["r"], "type": t["type"],
                                "culture": t["culture"], "civ": t["civ"], "destroyed": t["destroyed"], "hidden": True,
                                "pop": len(s.npcs.by_town.get(t["id"], []))})
        return out

    # ================================================================== the map's view and its marker
    def set_view(self, msg):
        v = clean_map_view(msg)
        if v is not None:
            self.s.player.map_view = v

    def set_marker(self, msg):
        """A right-click on the map: the marker there - or, with one already set, gone (clear)."""
        s = self.s
        p = s.player
        mk = None if msg.get("clear") else clean_marker({"x": msg.get("x"), "z": msg.get("z"), "y": 0})
        if mk is not None:
            size = s.wm.size
            mk["x"] = round(max(0.5, min(size - 0.5, mk["x"])), 1)
            mk["z"] = round(max(0.5, min(size - 0.5, mk["z"])), 1)
            mk["y"] = self._map_ground(mk["x"], mk["z"])
        p.marker = mk
        s.app.broadcast({"t": "marker", "marker": mk})

    # ================================================================== the map's address book
    def set_bookmark(self, msg):
        """A place bookmarked (add: a town's id, "site:<id>", "marker") or let go (remove: a bookmark's id).  Only a place
        on your map can be bookmarked (in creative mode, any): its name and where it is come from the world."""
        s = self.s
        p = s.player
        book = [b for b in (p.bookmarks or []) if isinstance(b, dict)]
        rem = msg.get("remove")
        if rem is not None:
            book = [b for b in book if b.get("id") != str(rem)]
        else:
            b = self._bookmark_of(str(msg.get("add") or ""), msg.get("name"))
            if b is None:
                return False
            book = [b] + [x for x in book if x.get("id") != b["id"]]
            book = book[:BOOKMARKS_MAX]
        p.bookmarks = book
        s.app.broadcast({"t": "bookmarks", "list": book})
        return True

    def _bookmark_of(self, to, name=None):
        s = self.s
        cr = self.creative()
        at = round(s.clock.t, 1)
        if to == "marker":
            mk = s.player.marker
            if not mk:
                return None
            return {"id": "spot:%s,%s" % (mk["x"], mk["z"]), "kind": "spot", "name": bookmark_name(name, "Marked spot"), "x": mk["x"], "z": mk["z"],
                    "sub": None, "at": at}
        if to.startswith("site:"):
            q = next((q for q in getattr(s.wm, "pois", None) or [] if "site:" + str(q.get("id")) == to), None)
            if q is None or not (cr or to in self.found_sites() or q.get("found") or q.get("discovered")):
                return None
            return {"id": to, "kind": "site", "name": site_name(q), "x": round(q["x"], 1), "z": round(q["z"], 1), "sub": q.get("kind"), "at": at}
        t = s.town_by_id.get(to)
        if t is None or not (cr or (s.town_known(t) and to in self.discovered())):
            return None
        return {"id": t["id"], "kind": "town", "name": t["name"], "x": round(t["x"], 1), "z": round(t["z"], 1), "sub": t["type"], "at": at}

    # ================================================================== the plan
    def _plan_of(self, t):
        pl = self._plans.get(t["id"])
        if pl is None:
            from ..build.city_engine import plan_town
            try:
                pl = plan_town(t, self.s.seed)
            except Exception:
                errors.report("fast travel")
                pl = {"streets": {}, "plots": [], "y": int(t.get("h", 64) or 64), "cx": t["x"], "cz": t["z"]}
            if len(self._plans) > 24:
                self._plans.clear()
            self._plans[t["id"]] = pl
        return pl

    def centre(self, t):
        """The heart of a town: the seat of the realm in a capital, else its square, market hall, town hall, temple...
        {"kind", "x", "y", "z", "label", "face"}: a point to search from for a place to stand (not yet checked)."""
        s = self.s
        ents = [e for e in s.townreg.buildings.get(t["id"], []) if e.get("status") in ("built", "ruin")]
        civ = s.hist.civ(t.get("civ")) if hasattr(s.hist, "civ") else None
        capital = bool(t.get("capital")) or bool(civ and civ.get("capital") == t["id"])

        def door(e):
            o = e.get("outside") or e.get("door")
            if not o:
                return None
            d = e.get("door") or o
            return {"x": o[0] + 0.5, "y": o[1], "z": o[2] + 0.5, "face": [d[0] + 0.5, d[2] + 0.5]}

        def the(e, default):
            n = e.get("name") or e.get("label") or default
            return n if n.lower().startswith("the ") else "the " + n

        if capital:
            seats = [e for e in ents if e["kind"] in SEAT_KINDS]
            if not seats and t.get("culture") == "neo":            # (the Prefectures govern from an office tower)
                seats = sorted((e for e in ents if e["kind"] == "office"), key=lambda e: 0 if e.get("district") == "civic" else 1)
            for e in seats:
                d = door(e)
                if d:
                    word = {"palace": "palace", "longhall": "longhall", "office": "prefectural tower"}.get(e["kind"], "great hall")
                    return dict(d, kind="seat", label="before %s, the seat of the realm" % the(e, word), building=e["key"])
        for e in ents:
            if e["kind"] == "plaza":
                x, z = (e["x0"] + e["x1"]) / 2.0 + 0.5, (e["z0"] + e["z1"]) / 2.0 + 0.5
                return {"kind": "square", "x": x, "y": e["y"] + 1, "z": z, "face": [x, z - 4], "label": "in %s" % the(e, "town square"),
                        "plaza": [e["x0"], e["z0"], e["x1"], e["z1"]]}
        for kind in CENTRE_KINDS:
            for e in ents:
                if e["kind"] == kind:
                    d = door(e)
                    if d:
                        return dict(d, kind="hall", label="outside %s" % the(e, kind.replace("_", " ")), building=e["key"])
        x, y, z = s.townreg.spawn_point(t)
        return {"kind": "centre", "x": x + 0.5, "y": y, "z": z + 0.5, "face": [t["x"], t["z"]], "label": "in the centre of town"}

    def arrival_target(self, t):
        """Where the journey ends: the player's respawn point if it is in that town (their waypoint, or beside the bed
        they sleep in), else the town's centre."""
        s = self.s
        p = s.player
        reg = s.townreg
        wp = p.waypoint
        if wp and reg.town_at(wp[0] + 0.5, wp[2] + 0.5) is t:
            return {"kind": "waypoint", "x": wp[0] + 0.5, "y": wp[1] + 1, "z": wp[2] + 0.5, "face": [wp[0] + 0.5, wp[2] + 0.5],
                    "label": "at your waypoint", "wp": list(wp)}
        sp = p.spawn
        if sp and reg.town_at(sp[0], sp[2]) is t and abs((sp[1] % 1.0) - 0.6) < 0.02:
            bed = [int(math.floor(sp[0])), int(math.floor(sp[1] - 0.6 + 1e-3)), int(math.floor(sp[2]))]
            return {"kind": "bed", "x": bed[0] + 0.5, "y": bed[1], "z": bed[2] + 0.5, "face": [bed[0] + 0.5, bed[2] + 0.5],
                    "label": "beside your bed", "bed": bed}
        return self.centre(t)

    def companions(self):
        """Who comes along: the party (not those told to wait), the person on the collar chain, following pets - and
        who stays: party members told to wait, someone chained to a wall."""
        s = self.s
        p = s.player
        npcs = s.npcs
        come, wait, gone = [], [], []
        for nid in p.party:
            n = npcs.active.get(nid)
            sm = npcs.index.get(nid) or {}
            if n is None:
                if sm.get("alive") and sm.get("state") not in ("capsule", "dead"):
                    gone.append(nid)                       # (in the background: they turn up where you arrive)
                continue
            if not n.alive:
                continue
            (wait if n.d.get("party_wait") else come).append(n)
        chain = npcs.active.get(p.leash) if p.leash else None
        if chain is not None and (not chain.alive or not chain.d.get("collar") or math.dist(chain.pos, p.pos) > 14.0):
            chain = None
        if chain is not None and chain in come:
            come.remove(chain)
        hooked = [n for n in npcs.active.values() if n.alive and (n.d.get("collar") or {}).get("hook") and
                  (n.d.get("collar") or {}).get("by") == p.id]
        pets, mount = [], None
        for c in s.creatures.items.values():
            if c.owner != p.id or not c.alive or c.stay:
                continue
            if not (c.temper == "pet" or c.stay is False):
                continue
            if math.dist(c.pos, p.pos) > 48.0:
                continue
            pets.append(c)
            spec = FA.get(c.species) or {}
            if spec.get("tame") == "mount" and mount is None and math.dist(c.pos, p.pos) < 16.0:
                mount = c
        return {"come": come, "wait": wait, "gone": gone, "chain": chain, "hooked": hooked, "pets": pets, "mount": mount}

    def _pace(self, comp):
        """The pace of the slowest walker (1.0 = your own, WALK), and whether you ride."""
        p = self.s.player
        k = 1.0
        if p.body.health() < 0.5 or p.body.energy < 0.15:
            k = 0.8
        walkers = list(comp["come"]) + ([comp["chain"]] if comp["chain"] is not None else [])
        for n in walkers:
            a = getattr(n, "age", 30)
            f = 0.75 if a > 62 else (0.85 if a < 16 else 1.0)
            if n.body.energy < 0.15 or n.body.health() < 0.5:
                f *= 0.8
            if n is comp["chain"]:
                f *= 0.85                                   # (dragged along, or trudging)
            k = min(k, f)
        if comp["mount"] is not None and not walkers:
            return RIDE_K, "riding"
        return k, "walking"

    def _route(self, start, goal):
        lm = R.landmap(self.s.wm)
        if int(getattr(self.s.wm, "version", 1) or 1) < 2:
            return lm, None                    # (the route planner reads generation-2 maps: an old world is walked as the crow flies)
        try:
            return lm, R.plan_route(lm, (start[0], start[1]), (goal[0], goal[1]), max_nodes=60000)
        except Exception:
            errors.report("fast travel")
            return lm, None

    def _crow(self, start, goal, speed):
        """A way without a planned route (an old world): the straight line over the map's ground, with a detour of
        DETOUR - its points, length and walking time."""
        wm = self.s.wm
        d = math.hypot(goal[0] - start[0], goal[2] - start[2])
        n = max(1, int(d // 32))
        pts = []
        t = 0.0
        for i in range(n + 1):
            k = i / n
            x, z = start[0] + (goal[0] - start[0]) * k, start[2] + (goal[2] - start[2]) * k
            try:
                h, b, _ = wm.column(int(x), int(z))
                f = R._FACT[b] if 0 <= b < len(R._FACT) else 1.2
            except Exception:
                h, f = start[1], 1.2
            pts.append([round(x, 1), h + 1, round(z, 1), ""])
            if i:
                t += (d / n) * min(2.5, f) * DETOUR / speed
        return pts, d * DETOUR, t

    def _legs(self, lm, pts, speed):
        """Cumulative walking time along the route's legs (as routes.walk_time counts it) - to find where the travellers
        are at any moment."""
        out = []
        acc = 0.0
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            d = math.hypot(b[0] - a[0], b[2] - a[2])
            f = lm.factor_at((a[0] + b[0]) * 0.5, (a[2] + b[2]) * 0.5)
            if a[3] == "ford" or b[3] == "ford":
                f = max(f, 2.5)
            acc += d * f / speed + max(0.0, b[1] - a[1]) * 0.6
            out.append((acc, a, b))
        return out

    def _pos_at(self, job, t):
        """Where the travellers are at clock time t: along the route by the walking done, then across the water."""
        sch, legs = job["sch"], job["legs"]
        w = walked_by(sch, t)
        if legs:
            if w >= legs[-1][0]:
                end = legs[-1][2]
                if sch["boat"] > 0:
                    bseg = sch["segs"][-1]
                    k = max(0.0, min(1.0, (t - bseg[1]) / max(1e-6, bseg[2] - bseg[1])))
                    g = job["goal"]
                    return [end[0] + (g[0] - end[0]) * k, end[1], end[2] + (g[2] - end[2]) * k]
                return [end[0], end[1], end[2]]
            prev = 0.0
            for acc, a, b in legs:
                if w <= acc:
                    k = (w - prev) / max(1e-6, acc - prev)
                    return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]
                prev = acc
        a, g = job["start"], job["goal"]
        k = max(0.0, min(1.0, (t - sch["t0"]) / max(1e-6, sch["dur"])))
        return [a[0] + (g[0] - a[0]) * k, a[1] + (g[1] - a[1]) * k, a[2] + (g[2] - a[2]) * k]

    def _compute(self, to, instant=False):
        """The journey to a town (or, in creative mode, anywhere on the map) as it stands now: (public plan for the
        browser, internals for the journey) - or (error plan, None).  instant (creative mode only): arrive at once, no
        time passing."""
        s = self.s
        p = s.player
        dest = self.destination(to)
        if dest is None:
            return {"ok": False, "reason": "You know of no such place.", "error": "unknown"}, None
        cr = self.creative()
        instant = bool(instant) and cr
        t = dest.get("town")
        here = s.townreg.town_at(p.pos[0], p.pos[2])
        visited = self.visited()
        tg = self.arrival_target(t) if t is not None else self._wild_target(dest)
        comp = self.companions()
        k, pace = self._pace(comp)
        speed = WALK * k
        start = [p.pos[0], p.pos[1], p.pos[2]]
        goal = [tg["x"], tg["y"], tg["z"]]
        lm, route = self._route((start[0], start[2]), (goal[0], goal[2]))
        straight = math.hypot(goal[0] - start[0], goal[2] - start[2])
        road = boat = 0.0
        walk_s = 0.0
        pts = []
        if route and route.get("pts"):
            pts = [list(q) for q in route["pts"]]
            road = float(route.get("len", R.route_length(pts)))
            walk_s = R.walk_time(lm, pts, speed=speed)
            last = pts[-1]
            gap = math.hypot(goal[0] - last[0], goal[2] - last[2])
            if gap > GAP_WALK:
                boat = gap
            elif gap > 0.5:
                pts.append([goal[0], last[1], goal[2], ""])
                walk_s += gap / speed
                road += gap
        else:
            pts, road, walk_s = self._crow(start, goal, speed)
        boat_s = boat / FERRY + FERRY_WAIT if boat > 0 else 0.0
        t0 = s.clock.t
        sch = schedule(t0, walk_s, boat_s) if not instant else schedule(t0, 0.0, 0.0)
        legs = self._legs(lm, pts, speed) if len(pts) >= 2 else []
        job = {"to": dest["id"], "dest": dest, "t0": t0, "t1": t0 + sch["dur"], "sch": sch, "legs": legs, "pts": pts, "start": start,
               "goal": goal, "target": tg, "comp": comp, "pace": pace, "instant": instant}
        lab = self._clock_label
        coming = [n.d.get("first") or n.name for n in comp["come"]]
        pets = [c.name or c.label().title() for c in comp["pets"]]
        stays = [n.d.get("first") or n.name for n in comp["wait"]] + [n.d.get("first") or n.name for n in comp["hooked"]]
        meals = sum(s_["n"] for s_ in p.inv.slots if _meal_ok(s_))
        drinks = sum(s_["n"] for s_ in p.inv.slots if _drink_ok(s_))
        fc = self._forecast(job) if not instant else None
        if t is not None:
            civ = s.hist.civ(t.get("civ")) if hasattr(s.hist, "civ") else None
            to_pub = {"id": t["id"], "name": t["name"], "kind": "town", "type": t["type"], "culture": t["culture"],
                      "destroyed": bool(t["destroyed"]), "civ": civ["name"] if civ else None, "x": t["x"], "z": t["z"],
                      "hidden": not s.town_known(t)}
        else:
            to_pub = {"id": dest["id"], "name": dest["name"], "kind": dest["kind"], "x": round(dest["x"], 1), "z": round(dest["z"], 1)}
            if dest["kind"] == "site":
                to_pub["site"] = dest["site"].get("kind")
            elif dest["kind"] == "exp":
                to_pub["state"] = dest["ex"].get("state")
        pub = {"to": to_pub, "kind": dest["kind"], "creative": cr, "instant": instant,
               "visited": t is not None and t["id"] in visited, "here": here["id"] if here else None,
               "dist": round(road + boat), "road": round(road), "boat": round(boat), "straight": round(straight),
               "dur": round(sch["dur"], 2), "label": fmt_duration(sch["dur"]) if not instant else "at once",
               "depart": lab(t0), "arrive": lab(t0 + sch["dur"]),
               "arrive_t": round(t0 + sch["dur"], 2), "nights": sch["nights"], "rests": sch["rests"], "pace": pace,
               "mount": (comp["mount"].name or comp["mount"].label().title()) if comp["mount"] is not None and pace == "riding" else None,
               "arrival": tg["label"], "arrival_kind": tg["kind"], "party": coming, "pets": pets,
               "chain": (comp["chain"].d.get("first") or comp["chain"].name) if comp["chain"] is not None else None,
               "stays": stays, "supplies": {"meals": meals, "drinks": drinks}, "forecast": fc,
               "route": [[round(q[0]), round(q[2])] for q in pts[::max(1, len(pts) // 60)]] + ([[round(goal[0]), round(goal[2])]] if pts else [])}
        reason = self.refusal(dest, pub, here, fc, tg)
        pub["reason"] = reason
        pub["ok"] = reason is None
        return pub, job

    def plan(self, to, instant=False):
        return self._compute(to, instant)[0]

    def _clock_label(self, t):
        c = Clock.from_json(self.s.clock.to_json())
        c.t = t
        return c.label()

    def _travellers(self, comp, dry=False):
        """The bodies on the road: the player, the party (who may share the player's pack), the person on the chain,
        and those waiting where they were left.  dry: copies, for a forecast that changes nothing."""
        p = self.s.player
        cb = copy_body if dry else (lambda b: b)
        ci = copy_inv if dry else (lambda i: i)
        me = Traveller("player", cb(p.body), ci(p.inv), p.outfit, p.name)
        out = [me]
        for n in comp["come"]:
            out.append(Traveller("npc", cb(n.body), ci(n.inv), n.outfit, n.d.get("first", n.name), npc=None if dry else n, share=me))
        if comp["chain"] is not None:
            n = comp["chain"]
            out.append(Traveller("npc", cb(n.body), ci(n.inv), n.outfit, n.d.get("first", n.name), npc=None if dry else n))
        if not dry:
            for n in comp["wait"]:
                out.append(Traveller("npc", n.body, n.inv, n.outfit, n.d.get("first", n.name), npc=n, waits=True, wallet=n.wallet))
        return out

    def _forecast(self, job):
        """How the player will be on arrival: a dry run of the road with today's weather, everyone eating from copies of
        their packs (the party sharing a copy of yours)."""
        trs = self._travellers(job["comp"], dry=True)
        try:
            self._live(trs, job, job["t0"], job["t1"], dry=True)
        except Exception:
            errors.report("fast travel")
        tr = trs[0]
        b = tr.body
        return {"hunger": round(b.hunger, 2), "thirst": round(b.thirst, 2), "energy": round(b.energy, 2), "ate": tr.ate,
                "drank": tr.drank, "streams": tr.streams, "shared": tr.gave, "alive": bool(b.alive), "dehyd": round(b.dehyd, 2),
                "starve": round(b.starve, 2), "health": round(b.health(), 2),
                "party_hungry": sum(1 for t_ in trs[1:] if t_.body.hunger > 0.75 or t_.body.thirst > 0.75)}

    # ================================================================== refusals
    def _standing(self):
        p = self.s.player
        w = self.s.world
        x, z = int(math.floor(p.pos[0])), int(math.floor(p.pos[2]))
        y = int(math.floor(p.pos[1] + 0.1))                 # (a path block is 15/16 high: its top is just below the cell)
        for yy in (y, y - 1, y + 1):
            ok = nav.node_ok(w, x, yy, z)
            if ok is not None and abs(ok[0] - p.pos[1]) < 0.35:
                return True
        return False

    def threats(self):
        """Who or what makes setting off impossible right now: [(kind, text)]."""
        s = self.s
        p = s.player
        out = []
        for c in s.creatures.near(p.pos, 16.0):
            if c.alive and c.hostile:
                out.append(("creature", "Not with %s so close!" % ("a " + c.label() if not c.name else c.name)))
                break
        npcs = s.npcs
        for n in npcs.active.values():
            if not n.alive or n.body.unconscious or math.dist(n.pos, p.pos) > 40.0:
                continue
            br = npcs.brains.get(n.id)
            cur = br.current if br else None
            if cur is None:
                continue
            tgt = None
            if cur.name == "pursue":
                tgt = (getattr(cur, "it", None) or {}).get("target")
            elif cur.name == "fight":
                tgt = getattr(cur, "target", None)
            if tgt == p.id:
                guard = n.d.get("profession") in ("guard", "soldier")
                out.append(("angry", ("A guard is coming after you!" if guard else "%s is coming after you!" % n.d.get("first", n.name))))
                break
        if not any(k == "angry" for k, _ in out) and getattr(p, "bounty", 0.0) > 0:
            for n in npcs.active.values():
                if n.alive and not n.sleeping and n.d.get("profession") in ("guard", "soldier") and math.dist(n.pos, p.pos) < 18.0:
                    out.append(("guard", "A guard has an eye on you: pay the fine you owe (%.0f) at the guardhouse first." % p.bounty))
                    break
        return out

    def shut_in(self):
        """Is the player held - shut in with no way out on foot (doors open to them, locked ones too: they can unlock
        them)?  A bounded flood fill over the walkable cells, as people find out they are shut in (ai/situation.py)."""
        s = self.s
        p = s.player
        cell = (int(math.floor(p.pos[0])), int(math.floor(p.pos[1] + 0.1)), int(math.floor(p.pos[2])))
        if nav.node_ok(s.world, *cell) is None:
            return False
        return not self._walk_away(p.pos)

    def refusal(self, dest, pub, here, fc, tg=None):
        """Why the journey can't be made now (words for the player), or None.  Creative mode keeps only the physical
        reasons: already there, already on the road, seated or asleep, nowhere to stand at the other end."""
        s = self.s
        p = s.player
        cr = self.creative()
        if "town" not in dest and dest.get("kind") not in NEAR and dest.get("id") in s.town_by_id:
            dest = {"kind": "town", "id": dest["id"], "name": dest["name"], "x": dest["x"], "z": dest["z"], "town": dest}  # (a town itself)
        name = dest["name"]
        t = dest.get("town")
        if self.job is not None:
            return "You are already on the road."
        if not p.body.alive:
            return "The dead don't travel."
        if t is not None:
            if t["id"] not in self.visited() and not cr:
                return "You haven't been to %s yet: you can only travel to towns you have visited." % name
            if here is not None and here["id"] == t["id"]:
                return "You are already in %s." % name
        else:
            kind = dest["kind"]
            if not cr:
                return "You can only travel to towns you have visited (in creative mode, F4, anywhere on the map)."
            if math.hypot(dest["x"] - p.pos[0], dest["z"] - p.pos[2]) < NEAR.get(kind, 16.0):
                return {"site": "You are already at %s." % name, "exp": "You are already with them.",
                        "marker": "You are already at your marker."}.get(kind, "You are already there.")
            if tg is not None and tg.get("water"):
                return "There's nowhere to stand there: nothing but water all round."
        if p.sleeping or p.sitting:
            return "Get up first."
        if p.body.unconscious or p.body.collapsed:
            return "You can barely stand."
        if cr:
            return None                            # (creative mode: no hunger, no harm, flying - nothing else holds you back)
        w = s.world
        x, z = int(math.floor(p.pos[0])), int(math.floor(p.pos[2]))
        for dy in (0.1, 1.0):
            v = w.get(x, int(math.floor(p.pos[1] + dy)), z)
            if v and B.IS_LIQUID[v]:
                return "You can't set off while swimming."
        v = w.get(x, int(math.floor(p.pos[1] + 0.1)), z)
        if v and B.CLIMB[v] and not self._standing():
            return "Get down from the ladder first."
        if not p.on_ground and not self._standing() and p.gamemode != "creative":     # (flying in creative mode is no fall)
            return "You need solid ground under your feet."
        th = self.threats()
        if th:
            return th[0][1]
        if p.body.total_bleed() > 0.3:
            return "You're bleeding: bind your wounds before a long walk."
        if self.shut_in():
            return "You're shut in: there is no way out of here on foot."
        if fc and (not fc.get("alive", True) or fc.get("dehyd", 0) > 0.6 or fc.get("starve", 0) > 0.6) and p.gamemode != "creative" \
                and not p.body.god:
            return "You wouldn't survive the journey with what you carry: take food and water."
        return None

    # ================================================================== setting off
    def on_message(self, conn, msg):
        t = msg.get("t")
        if t == "travel":
            self.start(conn, str(msg.get("to") or ""), instant=bool(msg.get("instant")))
            return True
        if t == "map_view":
            self.set_view(msg)
            return True
        if t == "map_marker":
            self.set_marker(msg)
            return True
        if t == "map_bookmark":
            self.set_bookmark(msg)
            return True
        return False

    def start(self, conn, to, instant=False):
        s = self.s
        pub, job = self._compute(to, instant)
        if not pub.get("ok") or job is None:
            self.stats["refused"] += 1
            reason = pub.get("reason") or "You can't travel there."
            s.send(conn, {"t": "travel", "phase": "refused", "to": to, "reason": reason})
            s.send(conn, {"t": "notify", "kind": "info", "text": reason})
            return False
        self._depart(job, pub)
        return True

    def _depart(self, job, pub):
        s = self.s
        p = s.player
        npcs = s.npcs
        comp = job["comp"]
        keep = {n.id for n in comp["come"]} | {n.id for n in comp["wait"]} | ({comp["chain"].id} if comp["chain"] is not None else set())
        # everyone left behind goes back to their life in the background (stamped with the hour of departure)
        for nid in list(npcs.active):
            if nid not in keep:
                try:
                    npcs.release(nid)
                except Exception:
                    errors.report("fast travel")
        for n in list(comp["come"]) + ([comp["chain"]] if comp["chain"] is not None else []):
            npcs.engaged.pop(n.id, None)
            npcs.convos.pop(n.id, None)
            br = npcs.brains.get(n.id)
            if br is not None and br.current is not None:
                try:
                    br.finish(npcs, interrupted=True)
                except Exception:
                    errors.report("fast travel")
            n.sleeping = False
            n.sitting = None
            n.vel = [0.0, 0.0, 0.0]
        # expeditions in the world go back to their abstract journey; the wild animals about fold away
        X = getattr(s, "explorers", None)
        if X is not None:
            for ex in list(X.exps.values()):
                if ex.get("active"):
                    try:
                        X._dematerialize(ex)
                    except Exception:
                        errors.report("fast travel")
        cm = s.creatures
        for gid in list(cm.eco.live):
            h = cm.eco.groups.get(gid)
            if h is not None and h.dormant is None:
                try:
                    cm._fold(h)
                except Exception:
                    errors.report("fast travel")
        p.open = None
        p.sprint = False
        p.noise = 0.0
        job["travellers"] = self._travellers(comp)
        job["pub"] = pub
        job["real_t0"] = time.time()
        job["note"] = []
        self._request(job["target"], ARRIVE_R)
        dest = job["dest"]
        frm = s.townreg.town_at(p.pos[0], p.pos[2])
        job["depart_msg"] = {"t": "travel", "phase": "depart", "to": dest["name"], "tid": dest["id"], "kind": dest["kind"],
                             "instant": bool(job.get("instant")), "from": frm["name"] if frm else None,
                             "dur": pub["dur"], "label": pub["label"], "depart": pub["depart"], "arrive": pub["arrive"],
                             "pace": pub["pace"], "nights": pub["nights"], "party": pub["party"], "pets": pub["pets"], "chain": pub["chain"],
                             "route": pub["route"], "start": [round(p.pos[0]), round(p.pos[2])], "goal": [round(job["goal"][0]), round(job["goal"][2])],
                             "size": s.wm.size, "arrival": pub["arrival"]}
        job["gen"] = self._journey(job)
        self.job = job
        self.stats["journeys"] += 1
        s.app.broadcast(job["depart_msg"])

    def _request(self, tg, r):
        w = self.s.world
        cx, cz = int(math.floor(tg["x"])) >> 4, int(math.floor(tg["z"])) >> 4
        for dx in range(-r, r + 1):
            for dz in range(-r, r + 1):
                w.request(cx + dx, cz + dz)

    # ================================================================== on the road
    def busy(self):
        return self.job is not None

    def allowed(self, t):
        return t in TRANSIT_OK

    def transit_step(self, dt):
        """A tick while the player is on the road: work through the journey within the tick's budget."""
        job = self.job
        if job is None:
            return
        end = time.perf_counter() + TICK_BUDGET
        try:
            while time.perf_counter() < end:
                if next(job["gen"]) == "wait":
                    break                              # waiting on the workers (chunks, the background): next tick
        except StopIteration:
            self.job = None
        except Exception:
            errors.report("fast travel")
            self._abort(job)

    def finish_now(self, limit=12.0):
        """Finish the journey at once (a save on the road): wait for the workers a little, then arrive regardless."""
        job = self.job
        if job is None:
            return
        job["now"] = True                      # (no watching the road go by: it is worked through at once)
        deadline = time.time() + limit
        try:
            while True:
                if time.time() > deadline:
                    job["hurry"] = True
                if next(job["gen"]) == "wait":
                    time.sleep(0.02)
        except StopIteration:
            self.job = None
        except Exception:
            errors.report("fast travel")
            self._abort(job)

    def _abort(self, job):
        """Something went wrong on the road: the clock where the journey ends, the player at the destination (or left
        where they were if that can't be done), and the world goes on."""
        s = self.s
        self.job = None
        try:
            s.clock.t = max(s.clock.t, job["t1"])
            spot = self._fallback_spot(job)
            if spot:
                s.player.pos = spot
                s.app.broadcast({"t": "correct", "pos": spot, "respawn": True})
        except Exception:
            errors.report("fast travel")
        s.app.broadcast({"t": "travel", "phase": "arrive", "pos": s.player.pos, "yaw": s.player.yaw, "summary": "You arrive, somehow."})

    def _journey(self, job):
        yield from self._road(job)
        yield from self._world(job)
        self._retarget(job)
        yield from self._people(job)
        yield from self._arrive(job)

    def _retarget(self, job):
        """A party of explorers walked on while you travelled (Explorers._advance_bg, in _world): the journey ends where
        they are now.  If they went home meanwhile, it ends where they were."""
        dest = job["dest"]
        if dest["kind"] != "exp":
            return
        X = getattr(self.s, "explorers", None)
        ex = X.exps.get(dest["ex"]["id"]) if X is not None else None
        if ex is None or not ex.get("away") or ex.get("state") not in XP.AWAY:
            job["note"].append("they had turned for home before you caught up with them")
            job["lost"] = True
            return
        pos = self._exp_pos(ex)
        if pos:
            tg = job["target"]
            tg.update(x=pos[0], y=pos[1], z=pos[2], face=[pos[0], pos[2]])
            job["goal"] = [pos[0], pos[1], pos[2]]
            self._request(tg, ARRIVE_R)

    # -- 2. the road: the clock, the weather and the travellers' bodies -------------------------------------------
    def _road(self, job):
        s = self.s
        t0, t1 = job["t0"], job["t1"]
        span = t1 - t0
        n = max(1, min(MAX_SLICES, int(math.ceil(span / SLICE)))) if span > 0 else 0
        # (the road takes a moment of real time too - ROAD_REAL seconds, more for a longer journey - so it can be watched)
        real = max(ROAD_REAL[0], min(ROAD_REAL[1], ROAD_REAL[0] + span / GAME_HOUR * 0.08))
        start = time.time()
        ta = t0
        w_acc, w_every = 0.0, 1          # (in a vast world one weather update costs more: fewer, longer ones - WEATHER_BUDGET)
        for k in range(n):
            while not job.get("hurry") and not job.get("now") and time.time() < start + real * k / n:
                yield "wait"
            tb = t1 if k == n - 1 else t0 + span * (k + 1) / n
            s.clock.t = tb
            w_acc += tb - ta
            if k % w_every == 0 or k == n - 1:
                c0 = time.perf_counter()
                try:
                    s.weather.update(w_acc)
                except Exception:
                    errors.report("fast travel")
                w_acc = 0.0
                if k == 0:
                    w_every = max(1, int(math.ceil(n * (time.perf_counter() - c0) / WEATHER_BUDGET)))
            self._live(job["travellers"], job, ta, tb)
            ta = tb
            if k % 3 == 0 or k == n - 1:
                at = self._pos_at(job, tb)
                s.app.broadcast({"t": "travel", "phase": "road", "p": round((tb - t0) / span, 3) if span > 0 else 1.0,
                                 "clock": s.clock.state(), "doing": DOING.get(seg_at(job["sch"], tb - 1e-3), "On the road"),
                                 "pos": [round(at[0], 1), round(at[2], 1)]})
            yield
        s.clock.t = t1                                   # exactly the journey's length, not a hair more or less
        yield

    def _live(self, travellers, job, ta, tb, dry=False):
        """The travellers live through [ta, tb] of the journey in BODY_STEP steps: walking, resting, camping asleep by
        a fire, on a boat (or waiting where they were left), in the weather where they are."""
        s = self.s
        weather = s.weather
        step = BODY_STEP * (2.0 if dry else 1.0)
        t = ta
        while t < tb - 1e-9:
            dt = min(step, tb - t)
            mid = t + dt * 0.5
            kind = seg_at(job["sch"], mid)
            pos = self._pos_at(job, mid)
            try:
                env0 = weather.env_at(pos)
            except Exception:
                env0 = {"temp_c": 15.0}
            water = None
            for tr in travellers:
                b = tr.body
                if not b.alive:
                    continue
                k = "wait" if tr.waits else kind
                env = dict(env0)
                here = water
                if tr.waits and tr.npc is not None:
                    try:
                        env = weather.env_at(tr.npc.pos)
                    except Exception:
                        pass
                    here = s.townreg.town_at(tr.npc.pos[0], tr.npc.pos[2]) is not None     # (a well or a tap in town)
                elif b.thirst > 0.4:
                    if water is None:
                        water = here = self._water_near(pos)
                else:
                    here = False
                env["warmth"] = C.outfit_warmth(tr.outfit)
                env["exertion"] = EXERTION.get(k, 0.1)
                asleep = k == "camp" or (tr.waits and (hour_at(mid) >= 22.0 or hour_at(mid) < 6.0))
                if k == "camp":
                    env["near_fire"] = True
                if asleep and (tr.bedroll or tr.waits):
                    env["blanket"] = True
                self._hold(tr, before=True)
                b.tick(dt, env, dt / GAME_HOUR)
                if asleep:
                    b.energy = min(1.0, b.energy + dt / GAME_HOUR * 0.11)
                    b.stamina = 1.0
                self._hold(tr, before=False)
                eat_from_pack(tr, water=bool(here))
                if tr.waits and here and b.hunger > 0.6 and tr.wallet >= 1.5:
                    tr.wallet -= 1.5                           # waiting in town: a meal bought at a stall
                    tr.bought += 1.5
                    b.hunger = max(0.0, b.hunger - 0.45)
                if not dry and tr.npc is not None:
                    tr.gh += dt / GAME_HOUR
                    if tr.gh >= 1.0 or t + dt >= tb - 1e-9:
                        self._mind(tr, k, asleep, env, t + dt)
            t += dt

    def _water_near(self, pos):
        """A stream, a river or a lake within reach of the way, or a town's wells (as an expedition fills its flasks)."""
        lm = R.landmap(self.s.wm)
        try:
            for dx, dz in ((0, 0), (12, 0), (-12, 0), (0, 12), (0, -12)):
                if lm.is_water(pos[0] + dx, pos[2] + dz):
                    return True
            return bool(lm.info(lm.cell_of(pos[0], pos[2])).town)
        except Exception:
            return False

    def _hold(self, tr, before):
        """God mode, creative mode, food switched off and paused meters hold on the road as they do at home."""
        s = self.s
        b = tr.body
        if tr.kind == "player":
            p = s.player
            if p.gamemode == "creative":
                if b is p.body:
                    p.hold_full()
                else:                                  # (the dry run's copy of the body)
                    b.hunger = b.thirst = b.dehyd = b.starve = 0.0
                    b.energy = 1.0
            elif b.god:
                b.hunger = b.thirst = 0.0
            return
        n = tr.npc
        if n is None:
            return
        if n.is_god():
            b.hunger = b.thirst = 0.0
            b.energy = max(b.energy, 0.5)
        if n.d.get("no_food"):
            b.hunger = b.thirst = 0.0
        if not before and n.d.get("paused"):
            try:
                s.npcs._hold_meters(n)
            except Exception:
                errors.report("fast travel")

    def _mind(self, tr, kind, asleep, env, now):
        """A companion's needs and feelings over the hours behind them."""
        n = tr.npc
        gh, tr.gh = tr.gh, 0.0
        flags = {"socialising": kind in ("walk", "rest", "camp", "boat") and not tr.waits, "sleeping": asleep,
                 "sitting": kind in ("rest", "boat"), "cold": env.get("temp_c", 15) < 5, "wet": bool(env.get("raining"))}
        try:
            n.mind.tick_needs(gh, flags)
            n.mind.intents.tick(now, gh)
            n.mind.decay(gh * GAME_HOUR)
        except Exception:
            errors.report("fast travel")

    # -- 3. the world over the hours behind ------------------------------------------------------------------------
    def _world(self, job):
        s = self.s
        gdt = job["t1"] - job["t0"]
        now = s.clock.t
        if gdt <= 0:
            return
        # the towns: development from everyday work (as TownRegistry.step adds it), then what each builds next
        # (the dormant towns of the largest worlds sleep through it, as they do in TownRegistry.step)
        reg = s.townreg
        for t in s.towns:
            st = reg.state.get(t["id"])
            if t["destroyed"] or not st or t["id"] in reg.dormant:
                continue
            pop = max(1, len(s.npcs.by_town.get(t["id"], [])))
            st["dev"] = st.get("dev", 0.0) + pop * 0.002 * gdt * (0.5 + st.get("happiness", 0.6))
        yield
        for i, t in enumerate(s.towns):
            st = reg.state.get(t["id"])
            if t["destroyed"] or not st or t["id"] in reg.dormant:
                continue
            try:
                reg._maybe_start_project(t, st)
            except Exception:
                errors.report("fast travel")
            if i % 4 == 3:
                yield
        # the markets: they settle, trade session by session, pay dividends at every midnight, shops restock
        yield from self._markets(job)
        # items on the ground age (and go, as they do after a while)
        ents = s.entities
        for e in list(ents.items.values()):
            e.age += gdt
            e.pickup_delay = 0.0
            if e.age > 1800 and not e.item.get("fav"):
                ents.items.pop(e.id, None)
        # crops and saplings in the world grow (those out of it catch up when their chunk comes back)
        try:
            s.interact._grow_step()
        except Exception:
            errors.report("fast travel")
        yield
        # the wild: every region breeds, recovers and turns with the seasons over the time behind; the young grow
        cm = s.creatures
        eco = cm.eco
        season = s.clock.season
        for i, rk in enumerate(list(eco.regions.keys())):
            try:
                eco._region_update(rk, eco.regions[rk], now, season)
            except Exception:
                errors.report("fast travel")
            if i % 24 == 23:
                yield
        try:
            cm._grow(now)
        except Exception:
            errors.report("fast travel")
        yield
        # every expedition out of the world walks its route to the hour of arrival
        X = getattr(s, "explorers", None)
        if X is not None and X.enabled:
            for ex in list(X.exps.values()):
                if ex.get("away") and not ex.get("active") and X.exps.get(ex["id"]) is ex:
                    try:
                        X._advance_bg(ex, now)
                    except Exception:
                        errors.report("fast travel")
                    yield
            X.t_seen = now

    def _markets(self, job):
        s = self.s
        econ = s.economy
        gdt = job["t1"] - job["t0"]
        k = 1.0 - 0.95 ** (gdt / 30.0)
        for m in econ.markets.values():
            for e in m.values():
                e["s"] += (10.0 - e["s"]) * k
                e["d"] += (10.0 - e["d"]) * k
        n = min(MARKET_STEPS, int(gdt / 15.0))
        for i in range(n):
            try:
                econ.market_step()
            except Exception:
                errors.report("fast travel")
                break
            if i % 6 == 5:
                yield
        # dividends: one payment for every midnight the journey passed (Economy.dividends pays one)
        nights = int(math.floor(job["t1"] / DAY_SECONDS + 0.25)) - int(math.floor(job["t0"] / DAY_SECONDS + 0.25))
        if nights > 0:
            p = s.player
            paid = 0.0
            for tick, sh in list(p.stocks.items()):
                c = econ.company(tick)
                if c and sh > 0:
                    paid += c["price"] * c["div"] / 12.0 * sh * nights
            if paid > 0:
                p.wallet = round(p.wallet + paid, 2)
                job["note"].append("dividends of %.2f were paid while you travelled" % paid)
        for i, st in enumerate(list(econ.stores.values())):
            if s.clock.t - st.get("restock_t", 0) > 900:
                try:
                    econ._restock(st)
                except Exception:
                    errors.report("fast travel")
            if i % 12 == 11:
                yield
        yield

    # -- 4. the people where you arrive ------------------------------------------------------------------------------
    def _people(self, job):
        """The towns about the destination are caught up by the background simulation before anyone there wakes."""
        s = self.s
        npcs = s.npcs
        tg = job["target"]
        from .npcs import ACTIVE_RADIUS
        towns = [t for t in s.towns if not t["destroyed"] and npcs.by_town.get(t["id"])
                 and math.hypot(t["x"] - tg["x"], t["z"] - tg["z"]) < t["r"] * 1.3 + ACTIVE_RADIUS + 16]
        deadline = time.time() + PEOPLE_WAIT
        while True:
            npcs.bg_collect()
            pending = False
            for t in towns:
                if t["id"] in npcs.bg_futures:
                    pending = True
                    continue
                st = s.townreg.state.get(t["id"]) or {}
                if s.clock.t - st.get("bg_t", s.clock.t - 60) > 30.0 and npcs.bg_dispatch(t, min_gap=1.0):
                    pending = True
            if not pending or time.time() > deadline or job.get("hurry"):
                break
            yield "wait"
        yield

    # -- 5. arrival ---------------------------------------------------------------------------------------------------
    def _arrive(self, job):
        s = self.s
        w = s.world
        p = s.player
        dest = job["dest"]
        t = dest.get("town")
        tg = job["target"]
        cx, cz = int(math.floor(tg["x"])) >> 4, int(math.floor(tg["z"])) >> 4
        need = [(cx + dx, cz + dz) for dx in range(-ARRIVE_R, ARRIVE_R + 1) for dz in range(-ARRIVE_R, ARRIVE_R + 1)]
        deadline = time.time() + CHUNK_WAIT
        while True:
            missing = [c for c in need if w.get_chunk(*c) is None]
            if not missing or time.time() > deadline or job.get("hurry"):
                break
            for c in missing:
                w.request(*c)
            yield "wait"
        if dest["kind"] == "exp" and not job.get("lost"):
            self._bring_in(job)                    # the party comes into the world where it is (and its camp with it)
        spot, face, where = yield from self._find_spot(job, t)
        if spot is None:
            spot = self._fallback_spot(job)
            face, where = tg.get("face"), ("in %s" % t["name"]) if t is not None else tg.get("label", "there")
        p.pos = [round(spot[0], 3), round(spot[1], 3), round(spot[2], 3)]
        p.vel = [0.0, 0.0, 0.0]
        p.on_ground = True
        p.sitting = None
        p.flying = False
        if face and math.hypot(face[0] - p.pos[0], face[1] - p.pos[2]) > 1.0:
            p.yaw = math.atan2(-(face[0] - p.pos[0]), -(face[1] - p.pos[2]))
        self._place_companions(job)
        self._settle_companions(job)
        if t is not None:
            self.mark_visited(t, quiet=True)
        # the view around the new place: the browser's chunks start generating now
        self._request({"x": p.pos[0], "z": p.pos[2]}, min(10, max(3, s.view_distance + 1)))
        if p.gamemode == "creative":
            p.hold_full()
        job["arrived"] = time.time()
        summary = self._summary(job, where)
        s.app.broadcast({"t": "correct", "pos": p.pos, "respawn": True})
        s.app.broadcast({"t": "travel", "phase": "arrive", "to": dest["name"], "tid": dest["id"], "kind": dest["kind"], "pos": p.pos,
                         "yaw": round(p.yaw, 4), "summary": summary, "clock": s.clock.state(), "where": where})
        s.app.broadcast({"t": "hud", "hud": p.hud(), "clock": s.clock.state(), "weather": s.weather.state(p.pos)})
        s.push_inventory()
        s.notify("town", summary)
        self.stats["last_ms"] = round((time.time() - job["real_t0"]) * 1000.0, 1)
        self.last = {"to": dest["id"], "dest": dest["kind"], "t0": job["t0"], "t1": job["t1"], "dur": job["t1"] - job["t0"],
                     "pos": list(p.pos), "where": where, "kind": job["target"]["kind"], "ms": self.stats["last_ms"],
                     "ate": job["travellers"][0].ate, "drank": job["travellers"][0].drank, "instant": bool(job.get("instant")),
                     "target": [round(tg["x"], 2), round(tg["y"], 2) if tg.get("y") is not None else None, round(tg["z"], 2)]}
        yield

    def _bring_in(self, job):
        """Travelling to a party of explorers: they come into the world where they are by the hour of arrival - each of
        them once, on the ground there, their camp set up if they are camping (Explorers.materialize) - before you are
        set down beside them (never in the middle of their camp)."""
        X = getattr(self.s, "explorers", None)
        ex = X.exps.get(job["dest"]["ex"]["id"]) if X is not None else None
        if ex is None or not ex.get("away") or ex.get("state") not in XP.AWAY:
            return None
        if not ex.get("active"):
            try:
                X.materialize(ex)
            except Exception:
                errors.report("fast travel")
        tg = job["target"]
        ln = self.s.npcs.active.get(ex.get("leader")) if ex.get("active") else None
        if ln is not None:
            tg.update(x=ln.pos[0], y=ln.pos[1], z=ln.pos[2], face=[ln.pos[0], ln.pos[2]])
        camp = ex.get("camp") or {}
        avoid = [camp["fire"]] if camp.get("fire") else []
        avoid += [b.get("p") for b in camp.get("beds") or [] if b.get("p")]
        tg["avoid"] = avoid
        return ex

    def _summary(self, job, where):
        tr = job["travellers"][0]
        sch = job["sch"]
        dest = job["dest"]
        kind = dest["kind"]
        took = "at once" if job.get("instant") else "after %s on the road" % fmt_duration(job["t1"] - job["t0"])
        if kind == "town":
            line = "You arrive in %s, %s, %s" % (dest["name"], where, took)
        elif kind == "exp" and not job.get("lost"):
            line = "You catch up with %s %s" % (dest["name"], took)
        else:
            line = "You arrive %s %s" % (where, took)
        if sch["nights"]:
            line += " (%d night%s camping)" % (sch["nights"], "" if sch["nights"] == 1 else "s")
        line += "."
        eats = []
        if tr.ate:
            eats.append("ate %s" % ("a meal" if tr.ate == 1 else "%d meals" % tr.ate))
        if tr.drank:
            eats.append("drank %s" % ({1: "once", 2: "twice"}.get(tr.drank) or "%d times" % tr.drank))
        if eats:
            line += " You %s from your pack." % " and ".join(eats)
        if tr.streams:
            line += " You drank at streams and wells along the way."
        if tr.gave:
            line += " Your companions shared %d meal%s and drink%s from your pack." % (tr.gave, "" if tr.gave == 1 else "s",
                                                                                     "" if tr.gave == 1 else "s")
        b = tr.body
        feel = []
        if b.hunger > 0.6:
            feel.append("hungry")
        if b.thirst > 0.6:
            feel.append("thirsty")
        if b.energy < 0.25:
            feel.append("worn out")
        if feel:
            line += " You are %s." % " and ".join(feel)
        for n in job.get("note", []):
            line += " " + n[0].upper() + n[1:] + "."
        return line

    def _find_spot(self, job, t):
        """Where to stand on arrival: (pos, face point, words) - beside the bed, at the waypoint, in a town's centre, or
        out in the open country beside a site of the lost age, a party of explorers or the map marker.  A generator (the
        open country is searched a few rings at a time, within the tick's budget)."""
        s = self.s
        tg = job["target"]
        if tg["kind"] in ("site", "exp", "marker"):
            town = s.townreg.town_at(tg["x"], tg["z"]) if tg["kind"] == "marker" else None
            if town is not None:
                at = self._open_cell(tg, town)            # (a marker in a town: its streets, as for any town)
                if at is not None:
                    return at, tg.get("face"), tg.get("label")
            at = yield from self._wild_spot(tg, r0=3 if tg["kind"] == "exp" else 0, rmax=WILD_R, avoid=tg.get("avoid") or ())
            if at is not None:
                return at, tg.get("face"), tg.get("label")
            return None, None, None
        if tg["kind"] == "waypoint":
            at = s._waypoint_stand()
            if at is not None:
                return at, tg["face"], "at your waypoint"
            job["note"].append("your waypoint was gone, so you made for the centre of town")
            tg = self.centre(t)
        elif tg["kind"] == "bed":
            at = self._beside_bed(tg["bed"])
            if at is not None:
                return at, tg["face"], "beside your bed"
            job["note"].append("your bed was gone, so you made for the centre of town")
            tg = self.centre(t)
        at = self._open_cell(tg, t)
        if at is not None:
            return at, tg.get("face"), tg.get("label") or "in the centre of town"
        return None, None, None

    def _beside_bed(self, bed):
        s = self.s
        w = s.world
        x, y, z = bed
        bid = w.get(x, y, z)
        if not bid or B.SHAPE[bid] != "bed":
            return None
        meta = w.get_meta(x, y, z)
        f = meta & 3
        dx, dz = B.DIRS[f]
        other = (x - dx, z - dz) if meta & 4 else (x + dx, z + dz)
        order = [f, (f + 1) & 3, (f + 3) & 3, (f + 2) & 3]
        for (bx, bz) in ((x, z), other):
            for d in order:
                ddx, ddz = B.DIRS[d]
                cx, cz = bx + ddx, bz + ddz
                for yy in (y, y - 1, y + 1):
                    pos = self._cell_ok(cx, yy, cz)
                    if pos is not None:
                        return pos
        return None

    def _cell_ok(self, x, y, z):
        """A safe place to stand at feet cell (x, y, z): room to stand, solid ground (not leaves, water or lava), not in
        water, furniture or anyone - or None."""
        s = self.s
        w = s.world
        ok = nav.node_ok(w, x, y, z)
        if ok is None or ok[1] < nav.STAND_H:
            return None
        feet, below = w.get(x, y, z), w.get(x, y - 1, z)
        if feet is None or below is None:
            return None
        if feet and (B.IS_LIQUID[feet] or B.FURNITURE[feet] is not None or B.SHAPE[feet] == "bed" or B.IS_STATION[feet]):
            return None
        if feet and B.SHAPE[feet] in GROUND_SHAPES and B.SOLID[feet]:
            below = feet                                    # (standing on a slab or a path block in the cell itself)
        elif not below or below == LAVA or B.IS_LIQUID[below] or B.IS_LEAVES[below] or B.FURNITURE[below] is not None \
                or B.IS_STATION[below] or B.SHAPE[below] not in GROUND_SHAPES:
            return None                                     # never on a fountain, a planter, a table, the leaves of a tree...
        pos = [x + 0.5, ok[0] + 0.01, z + 0.5]
        if nav.embedded(w, pos) or s.npcs.occupies(x, y, z):
            return None
        return pos

    def _stand_cell(self, x, z, y_ref=None):
        """A safe place to stand in column (x, z), or None.  In a town (y_ref: the feet height of its streets, which
        are all laid at the plan's height) only at street level - never up on a roof or the eaves over the street;
        elsewhere the highest place to stand, out in the open."""
        w = self.s.world
        if y_ref is not None:
            for dy in (0, 1, -1, 2, -2):
                pos = self._cell_ok(x, y_ref + dy, z)
                if pos is not None:
                    return pos
            return None
        hm = w.surface_y(x, z)
        if hm is None or hm == 255:
            return None
        for y in range(min(H - 3, hm + 1), max(1, hm - 8), -1):
            ok = nav.node_ok(w, x, y, z)
            if ok is None:
                continue
            if ok[1] < nav.STAND_H:
                return None
            return self._cell_ok(x, y, z)
        return None

    def _open_cell(self, tg, t):
        """The nearest open street or square cell to the target point that one can walk away from: never inside a
        building, never on a roof or the eaves over a street, never a hole one can't climb out of.  Streets are laid at
        the plan's height; where the land has covered one, the ground on top will do (it scores worse)."""
        s = self.s
        reg = s.townreg
        plan = self._plan_of(t)
        streets = plan.get("streets") or {}
        y_ref = int(plan["y"]) + 1 if plan.get("y") is not None else None      # (feet on the street, laid at the plan's height)
        cx, cz = int(math.floor(tg["x"])), int(math.floor(tg["z"]))
        cands = []
        first = None
        for r in range(0, 24):
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if max(abs(dx), abs(dz)) != r:
                        continue
                    x, z = cx + dx, cz + dz
                    e = reg.building_at(x, z)
                    pen = 0.0
                    if e is not None:
                        if e.get("kind") not in OPEN_KINDS:
                            continue                          # never inside a building (or on its roof)
                        pen = OPEN_KINDS[e["kind"]]
                    elif (x, z) not in streets:
                        pen = 2.0                             # open ground off the streets: a yard, a verge
                    pos = self._stand_cell(x, z, y_ref) if y_ref is not None else None
                    if pos is None:
                        pos = self._stand_cell(x, z)          # the ground on top (the land over a buried street)
                        if pos is None or not self._natural_ground(pos) or (y_ref is not None and abs(pos[1] - y_ref) > 8):
                            continue
                        pen += OFF_STREET
                    top = s.world.surface_y(x, z)
                    if top is not None and top != 255 and not self._open_above(x, int(math.floor(pos[1] + 0.1)), z, top):
                        pen += COVERED                        # (under eaves, an arch, a balcony: the open street a step on is better)
                    cands.append((math.hypot(dx, dz) + pen, pos))
                    if first is None:
                        first = r
            if first is not None and r >= first + 6 and len(cands) >= 12:
                break
        cands.sort(key=lambda c: c[0])
        for sc, pos in cands[:WALK_CHECKS]:
            if self._walk_away(pos):
                return pos
        return cands[0][1] if cands else None

    def _natural_ground(self, pos):
        """Standing on the land itself (or a street), not on something built: a roof, a slab, a stair, a plank."""
        w = self.s.world
        x, z = int(math.floor(pos[0])), int(math.floor(pos[2]))
        y = int(math.floor(pos[1] + 0.1))
        b = w.get(x, y - 1, z)
        if b is None or not b:
            b = w.get(x, y, z)
        return bool(b) and (b in XP.NATURAL_GROUND or "road" in B.BLOCKS[b]["tags"] or "natural" in B.BLOCKS[b]["tags"])

    # -- arriving out in the open country ---------------------------------------------------------------------------------
    def _wild_spot(self, tg, r0=0, rmax=WILD_R, avoid=()):
        """The nearest place to stand on the ground itself about tg (a site of the lost age, a party of explorers, the
        map marker): natural ground or a road - never a roof, a wall, a tree, water, lava or a pit - open to the sky or
        the trees (never under a roof), outside every building, and one can walk away from.  r0: no nearer than this
        (not in the middle of a party's camp); `avoid`: points to keep three steps from (a campfire, bedrolls).  A
        generator: it gives the tick back every few rings; returns the position or None."""
        s = self.s
        reg = s.townreg
        cx, cz = int(math.floor(tg["x"])), int(math.floor(tg["z"]))
        y_ref = tg.get("y")
        cands = []
        first = None
        for r in range(max(0, int(r0)), int(rmax) + 1):
            ring = [(0, 0)] if r == 0 else [(dx, dz) for dx in range(-r, r + 1) for dz in range(-r, r + 1) if max(abs(dx), abs(dz)) == r]
            for dx, dz in ring:
                x, z = cx + dx, cz + dz
                e = reg.building_at(x, z)
                if e is not None and e.get("kind") not in OPEN_KINDS:
                    continue                                  # never inside a building or on its roof
                pos = self._ground_spot(x, z)
                if pos is None:
                    continue
                sc = math.hypot(dx, dz)
                for a in avoid:
                    if a and math.hypot(pos[0] - a[0] - 0.5, pos[2] - a[2] - 0.5) < 3.0:
                        sc += 6.0
                if y_ref is not None:
                    sc += max(0.0, abs(pos[1] - y_ref) - 3.0) * 0.5     # (up a cliff or down a gully from it: worse)
                cands.append((sc, pos))
                if first is None:
                    first = r
            if first is not None and r >= first + 5 and len(cands) >= 10:
                break
            if r % 4 == 3:
                yield
        cands.sort(key=lambda c: c[0])
        for sc, pos in cands[:WALK_CHECKS]:
            if self._walk_away(pos):
                return pos
            yield
        return cands[0][1] if cands else None

    def _ground_spot(self, x, z):
        """A place to stand on the ground itself in column (x, z) - the land or a road, open to the sky or the trees above
        it - or None (a roof, a wall top, a tree's crown, water, lava, under a roof, the column not loaded)."""
        w = self.s.world
        top = w.surface_y(x, z)
        if top is None or top == 255:
            return None
        for y in range(min(H - 3, top + 1), max(1, top - 24), -1):
            ok = nav.node_ok(w, x, y, z)
            if ok is None or ok[1] < nav.STAND_H:
                continue
            pos = self._cell_ok(x, y, z)
            if pos is None or not self._earth(x, y, z):
                continue                                      # (leaves, a roof: look further down - the ground under the trees)
            if not self._open_above(x, y, z, top):
                return None                                   # under a roof: indoors
            return pos
        return None

    def _earth(self, x, y, z):
        """Is what the feet stand on in cell (x, y, z) the land itself or a road (not leaves, a log, a roof, a plank)?"""
        w = self.s.world
        f = w.get(x, y, z)
        b = f if (f and B.SOLID[f] and B.SHAPE[f] in GROUND_SHAPES) else w.get(x, y - 1, z)
        if not b:
            return False
        tags = B.BLOCKS[b]["tags"]
        if B.IS_LEAVES[b] or "log" in tags or B.IS_LIQUID[b] or b == LAVA:
            return False
        return b in XP.NATURAL_GROUND or "road" in tags or "natural" in tags

    def _open_above(self, x, y, z, top):
        """Nothing built over the head in column (x, z) - the sky, or only trees, rock and the like (natural)."""
        w = self.s.world
        for yy in range(y + 2, top + 1):
            b = w.get(x, yy, z)
            if b and ((B.SOLID[b] and "natural" not in B.BLOCKS[b]["tags"]) or B.IS_LIQUID[b]):
                return False                                  # (a roof - or water overhead: a cave under a lake)
        return True

    def _walk_away(self, pos):
        """Can someone standing here walk away - out into the world, not just round a closed room or a pit?  (The bounded
        flood fill people use to find they are shut in; every door opens.)"""
        s = self.s
        cell = (int(math.floor(pos[0])), int(math.floor(pos[1] + 0.1)), int(math.floor(pos[2])))
        try:
            ps = s.npcs.situ.start(cell, keys=lambda x, y, z: True)
            if ps is None:
                return False
            ps.step(SIT.CAP + 10)
            return s.npcs.situ.finish(ps, s.clock.t) is SIT.OPEN
        except Exception:
            errors.report("fast travel")
            return True

    def _fallback_spot(self, job):
        """When nothing better can be found: a place to stand about the target at street level, else the highest one,
        else the ground there by the map."""
        tg = job["target"]
        x, z = int(math.floor(tg["x"])), int(math.floor(tg["z"]))
        t = self.s.town_by_id.get(job.get("to"))
        y_ref = int(self._plan_of(t)["y"]) + 1 if t is not None and self._plan_of(t).get("y") is not None else None
        for ref in ((y_ref, None) if y_ref is not None else (None,)):
            for r in range(0, 6):
                for dx in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        if max(abs(dx), abs(dz)) != r:
                            continue
                        pos = self._stand_cell(x + dx, z + dz, ref)
                        if pos is not None:
                            return pos
        try:
            h = self.s.wm.column(x, z)[0]
        except Exception:
            h = int(tg.get("y", 64))
        return [x + 0.5, float(max(h + 1, int(tg.get("y", h + 1)))) + 0.05, z + 0.5]

    def _place_companions(self, job):
        """The party, the person on the chain and the pets beside the player."""
        s = self.s
        p = s.player
        comp = job["comp"]
        people = list(comp["come"]) + ([comp["chain"]] if comp["chain"] is not None else [])
        spots = self._spots_near(p.pos, len(people) + len(comp["pets"]))
        k = 0
        for n in people:
            at = spots[k] if k < len(spots) else None
            k += 1
            if at is None:
                s.npcs.teleport_near(n, p.pos)
            else:
                n.pos = list(at)
            n.vel = [0.0, 0.0, 0.0]
            n.on_ground = True
            n.yaw = math.atan2(-(p.pos[0] - n.pos[0]), -(p.pos[2] - n.pos[2]))
            n.d["loc"] = {"kind": "party" if n.d.get("party") else "street", "key": None}
        for c in comp["pets"]:
            at = spots[k] if k < len(spots) else None
            k += 1
            c.pos = list(at) if at is not None else [p.pos[0] + 1.0, p.pos[1], p.pos[2] + 1.0]
            c.vel = [0.0, 0.0, 0.0]
            c.safe = None
            c.goal = None
            if c.stay is False and c.home is not None:
                c.home = list(c.pos)
        # party members out of the world (in the background) turn up where you arrive
        for nid in comp["gone"]:
            sm = s.npcs.index.get(nid)
            if sm is not None and sm.get("alive"):
                sm["pos"] = [round(p.pos[0] + 1.5, 2), round(p.pos[1], 2), round(p.pos[2] + 1.5, 2)]
                sm["pos_valid"] = True
                sm["loc"] = {"kind": "party", "key": None}
                sm.pop("travel", None)

    def _spots_near(self, pos, n):
        out = []
        if n <= 0:
            return out
        x0, y0, z0 = int(math.floor(pos[0])), int(math.floor(pos[1] + 0.05)), int(math.floor(pos[2]))
        used = {(x0, z0)}
        for r in (1, 2, 3):
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if max(abs(dx), abs(dz)) != r or (x0 + dx, z0 + dz) in used:
                        continue
                    for dy in (0, 1, -1):
                        at = self._cell_ok(x0 + dx, y0 + dy, z0 + dz)
                        if at is not None:
                            out.append(at)
                            used.add((x0 + dx, z0 + dz))
                            break
                    if len(out) >= n:
                        return out
        return out

    def _settle_companions(self, job):
        """The hours behind them, for those who came along or waited: ageing, a birth due, what they make of it."""
        s = self.s
        npcs = s.npcs
        gdt = job["t1"] - job["t0"]
        now = s.clock.t
        comp = job["comp"]
        for tr in job["travellers"][1:]:
            n = tr.npc
            if n is None:
                continue
            if not n.body.alive:
                try:
                    npcs._death(n, n.body.cause_of_death or "the hardships of the road")
                except Exception:
                    errors.report("fast travel")
                continue
            if s.aging or n.age < 25.0:
                n.age += gdt / YEAR
                if n.age >= 25.0 and not s.aging:
                    n.age = 25.0
            bp = n.body.pregnant
            if bp and now >= bp.get("due", 1e18):
                npcs.birth_q.append({"mother": n.id, "father": bp.get("father"), "t": now})
                n.body.pregnant = None
            if tr.waits:
                if tr.bought:
                    n.wallet = max(0.0, n.wallet - tr.bought)
                continue
            dest = job["dest"]
            town = dest["name"] if dest["kind"] in ("town", "site") else "the wilds"
            if n is comp["chain"]:
                n.mind.feel("fear", 0.3, s.player.id, "dragged on a chain all the way to %s" % town, None, now)
                n.mind.feel("anger", 0.25, s.player.id, "taken so far from home", None, now)
                n.mind.remember(now, "captive", "%s dragged me on the chain all the way to %s (%s)" % (s.player.name, town, fmt_duration(gdt)),
                                s.player.id, [round(v) for v in n.pos], -0.7, 0.8, tags=["captive", "collar", "journey"])
            else:
                n.mind.remember(now, "journey", "We travelled with %s to %s (%s on the road)" % (s.player.name, town, fmt_duration(gdt)),
                                s.player.id, [round(v) for v in n.pos], 0.2, 0.4, tags=["journey"])
                if tr.ate == 0 and n.body.hunger > 0.7:
                    n.mind.feel("anger", 0.1, s.player.id, "nothing to eat on the road", None, now)
            n.next_think = now

    # ================================================================== explorers on the map
    def explorers_away(self):
        """Every party away from its home town - near the player in the world, or walking its route far away."""
        s = self.s
        X = getattr(s, "explorers", None)
        out = []
        if X is not None and X.enabled:
            npcs = s.npcs
            for ex in X.exps.values():
                if not ex.get("away") or ex.get("state") not in XP.AWAY:
                    continue
                pos = ex.get("pos")
                if ex.get("active"):
                    ln = npcs.active.get(ex.get("leader"))
                    if ln is not None:
                        pos = ln.pos
                if not pos:
                    continue
                home = s.town_by_id.get(ex.get("town")) or {}
                g = ex.get("goal") or {}
                back = ex.get("leg") == "back" or ex.get("state") == "returning"
                if back:
                    to = home.get("name") or "home"
                    goal = [home.get("x"), home.get("z")] if home else None
                else:
                    to = g.get("name") or "the unknown"
                    secret = g.get("type") == "hidden"
                    if secret:
                        ht = s.town_by_id.get(g.get("id"))
                        secret = ht is not None and not s.town_known(ht)
                    goal = None if secret or g.get("x") is None else [round(g["x"]), round(g["z"])]
                pts = (ex.get("route") or {}).get("pts") or []
                i = min(max(1, ex.get("ri", 1)), len(pts) - 1) if pts else 0
                d = None
                if pts:
                    q = pts[i]
                    dx, dz = q[0] - pos[0], q[2] - pos[2]
                    L = math.hypot(dx, dz)
                    if L > 0.5:
                        d = [round(dx / L, 3), round(dz / L, 3)]
                members = [X.name_of(nid) for nid in ex.get("members", [])]
                out.append({"id": ex["id"], "kind": ex.get("kind", "expedition"), "state": ex["state"], "leg": "back" if back else "out",
                            "leader": X.name_of(ex.get("leader")), "members": members, "size": len(members),
                            "town": home.get("name"), "tid": ex.get("town"), "pos": [round(pos[0], 1), round(pos[2], 1)],
                            "to": to, "goal": goal, "dir": d, "active": bool(ex.get("active")),
                            "days": round(max(0.0, s.clock.t - ex.get("t_depart", s.clock.t)) / DAY_SECONDS, 2),
                            "found": len(ex.get("found") or [])})
        return {"t": round(s.clock.t, 2), "list": out}

    # ================================================================== HTTP
    def http_get(self, path, q):
        if path == "travel":
            s = self.s
            p = s.player
            here = s.townreg.town_at(p.pos[0], p.pos[2])
            return 200, {"visited": sorted(self.visited()), "discovered": sorted(self.discovered()), "here": here["id"] if here else None,
                         "busy": self.job is not None,
                         "to": self.job["to"] if self.job else None, "creative": self.creative(), "places": self.places(),
                         "marker": p.marker, "view": p.map_view, "bookmarks": p.bookmarks or []}, "json"
        if path == "travel/plan":
            return 200, self.plan(str(q.get("to") or ""), instant=str(q.get("instant") or "") in ("1", "true", "yes")), "json"
        if path == "explorers/away":
            return 200, self.explorers_away(), "json"
        return None
