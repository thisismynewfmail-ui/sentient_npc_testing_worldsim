"""Interiors of generation 2: coffee houses, noodle bars, arcades, convenience stores, museum galleries and
explorers' lodges, and the pieces they are made from - serving counters with the staff behind and the customers in
front, a bar along the windows, café tables with cups, menus on the back wall, decoration hung on walls, and lights
that hang low and warm from the ceiling on chains.

Every placement goes through the Furnisher's flood-fill checks (Plan.reach / _fits), so no piece can cut a room, a
stand point or a customer's place at a counter off from the door.  Mixed into the house engine and the megastructure
builders (anything that provides self.bp, self.p, self.rng and the Furnisher helpers).
"""
from ..world import blocks as B

b = B.bid
N_, E_, S_, W_ = 0, 1, 2, 3
NEIGH = ((0, -1), (1, 0), (0, 1), (-1, 0))

# rooms that get a grid of lights instead of one in the middle
GRID_LIT = {"cafe", "noodle", "arcade", "konbini", "gallery", "lodge_hall", "taproom", "library", "hall", "nave", "shop",
            "guild", "stage_hall", "banking", "trading", "classroom", "ward", "workshop", "dining", "living", "warehouse", "barn"}
LIGHT_SPACING = {"cafe": 4, "noodle": 4, "taproom": 4, "lodge_hall": 4, "library": 4}


def menu_text(store_id, title=None, limit=7):
    """What the board behind the counter offers: the store's own goods (econ STORE_GOODS), by name."""
    try:
        from ..econ.market import STORE_GOODS
        from ..items.items import ITEMS
    except Exception:                              # pragma: no cover - the economy is always importable in the game
        return title or "Menu"
    lines = []
    for k in STORE_GOODS.get(store_id, []):
        if k.startswith(("b:", "@")):
            continue
        it = ITEMS.get(k)
        if it:
            lines.append(it.get("name") or k.replace("_", " ").title())
        if len(lines) >= limit:
            break
    return "\n".join(([title] if title else []) + lines) or (title or "Menu")


class Interiors:
    # ------------------------------------------------------------------ shared pieces
    def _open_plan(self, plan):
        """Cells someone can walk on, reachable from the entries."""
        return plan.reach()

    def _sittable(self, plan, x, z, reach):
        """A seat must keep a reachable walkable neighbour to be sat on."""
        for dx, dz in NEIGH:
            c = (x + dx, z + dz)
            if c in reach and plan.walk(c[0], c[1]):
                return True
        return False

    def _seat_at(self, plan, x, z, y, block, face, **data):
        """Put a seat (chair, stool) at (x, z) if blocking that cell keeps everything reachable and the seat itself can be
        approached.  Returns True when placed."""
        if not plan.free(x, z):
            return False
        before = plan.reach()
        blocked = {(x, z)}
        after = plan.reach(blocked)
        if len(after) != len(before - blocked) or not self._sittable(plan, x, z, after):
            return False
        self._put(plan, x, z, y + 1, block, face)
        self.bp.anchor("seat", x, y + 1, z, face=face, block=block, **data)
        return True

    def _counter_row(self, x0, z0, x1, z1, y, plan, back=2, block=None, register=True, face=N_):
        """A serving counter across the room `back` rows in front of the back wall: the vendor stands behind it, customers
        in front.  Both ends are kept open where possible so staff can always get round.  Returns (cz, run) or None."""
        bp = self.bp
        cz = z1 - back
        if cz - 1 < z0 or x1 - x0 + 1 < 4:
            return None
        runs, cur = [], []
        for x in range(x0 + 1, x1):
            if plan.free(x, cz):
                cur.append(x)
            else:
                if cur:
                    runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        cands = []
        for r in runs:
            for a in range(min(3, len(r))):
                for e in range(min(3, len(r))):
                    sub = r[a:len(r) - e]
                    if len(sub) >= 2 and sub not in cands:
                        cands.append(sub)
        cands.sort(key=lambda r: (-len(r), r[0]))
        before = plan.reach()
        block = block or b("shop_counter")
        for run in cands:
            mid = run[len(run) // 2]
            if not (plan.walk(mid, cz + 1) and plan.walk(mid, cz - 1)):
                continue
            blocked = {(x, cz) for x in run}
            after = plan.reach(blocked)
            if len(after) != len(before - blocked) or (mid, cz + 1) not in after or (mid, cz - 1) not in after:
                continue
            for x in run:
                self._put(plan, x, cz, y + 1, block, face)
            if register:
                bp.set(run[0], y + 1, cz, b("cash_register"), face)
            plan.mark(mid, cz + 1, "res")
            plan.mark(mid, cz - 1, "res")
            bp.anchor("counter", mid, y + 1, cz, face=face, stand=(mid, y + 1, cz + 1), customer=(mid, y + 1, cz - 1), block=block)
            return cz, run
        return None

    def _window_bar(self, x0, z0, x1, z1, y, plan, stool=None, top=None, cups=True):
        """A narrow bar under the front windows with stools facing out at the street - the best seats in a café."""
        bp = self.bp
        if z0 != 1 or z1 < z0 + 1:
            return 0                              # the room must lie against the front wall, with a row for the stools
        stool = stool or b("bar_stool")
        top = top or b("counter")
        win = self.p.get("window")
        n = 0
        for x in range(x0, x1 + 1):
            if abs(x - self.door_x) <= 1:
                continue
            wv = bp.get(x, y + 2, 0)
            if not wv or (win and wv != win and not B.BLOCKS[wv]["name"].startswith(("glass", "window", "steel_window", "paper"))):
                continue
            if not (plan.free(x, z0) and plan.free(x, z0 + 1)):
                continue
            before = plan.reach()
            blocked = {(x, z0), (x, z0 + 1)}
            after = plan.reach(blocked)
            if len(after) != len(before - blocked) or not self._sittable(plan, x, z0 + 1, after):
                continue
            self._put(plan, x, z0, y + 1, top, S_)
            self._put(plan, x, z0 + 1, y + 1, stool, N_)
            bp.anchor("seat", x, y + 1, z0 + 1, face=N_, block=stool, table=(x, y + 1, z0), bar=True)
            if cups and self.rng.random() < 0.45:
                bp.set(x, y + 2, z0, b("coffee_cup"))
            n += 1
        return n

    def _cafe_tables(self, x0, z0, x1, z1, y, plan, table=None, chair=None, cups=True, max_n=8, chairs=2):
        """Small tables, each with two (or more) chairs facing it and a cup or two on top; spaced so that every chair can
        be reached and nothing blocks the way between the door and the counter."""
        bp = self.bp
        table = table or b("cafe_table")
        chair = chair or self.p["chair"]
        n = 0
        for z in range(z0 + 1, z1, 3):
            for x in range(x0 + 1, x1, 3):
                if n >= max_n:
                    return n
                if not plan.free(x, z):
                    continue
                before = plan.reach()
                if not self._fits(plan, before, [(x, z)]):
                    continue
                self._put(plan, x, z, y + 1, table)
                bp.anchor("table", x, y + 1, z, block=table)
                got = 0
                for f in (1, 3, 0, 2):
                    if got >= chairs:
                        break
                    sx, sz = x + NEIGH[f][0], z + NEIGH[f][1]
                    if not (x0 <= sx <= x1 and z0 <= sz <= z1):
                        continue
                    if self._seat_at(plan, sx, sz, y, chair, (f + 2) & 3, table=(x, y + 1, z)):
                        got += 1
                if got == 0:
                    # a table nobody can sit at is only in the way
                    bp.set(x, y + 1, z, 0)
                    plan.mark(x, z, "free")
                    bp.anchors = [a for a in bp.anchors if not (a["kind"] == "table" and a["pos"] == (x, y + 1, z))]
                    continue
                if cups:
                    if self.rng.random() < 0.75:
                        bp.set(x, y + 2, z, b("coffee_cup"))
                n += 1
        return n

    def _back_wall_cells(self, x0, x1, back, y, height):
        """Cells on the back row whose wall behind is solid at the given height (for boards and decoration)."""
        bp = self.bp
        out = []
        stairs = getattr(self, "stair_cells", set())
        floors = getattr(self, "floors", 1)
        for x in range(x0, x1 + 1):
            wv = bp.get(x, y + height, back + 1)
            if not wv or B.SHAPE[wv] != "cube" or not B.OPAQUE[wv]:
                continue
            if bp.get(x, y + height, back) not in (None, 0):
                continue
            if any((x, k, back) in stairs for k in range(floors + 1)):
                continue
            out.append(x)
        return out

    def _menu_board(self, x0, z1, x1, y, text, prefer=None):
        """The menu on the back wall high above the counter, facing the room."""
        bp = self.bp
        xs = self._back_wall_cells(x0, x1, z1, y, 3)
        if not xs:
            return False
        c = prefer if prefer is not None else (x0 + x1) / 2.0
        x = min(xs, key=lambda q: (abs(q - c), q))
        bp.set(x, y + 3, z1, b("menu_board"), N_)
        bp.tile(x, y + 3, z1, {"type": "sign", "text": text})
        bp.anchor("sign", x, y + 3, z1, text=text)
        return True

    def _wall_hang(self, x0, z0, x1, z1, y, block, height=2, n=1, text=None):
        """Decoration hung on a wall above head height of anyone sitting (paintings, banners, maps, neon): it takes
        no floor, so it never gets in anyone's way.  Faces away from the wall."""
        bp = self.bp
        cells = []
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                if bp.get(x, y + height, z) not in (None, 0) or bp.get(x, y + 1, z) not in (None, 0) and B.SHAPE[bp.get(x, y + 1, z)] == "stairs":
                    continue
                for f, (dx, dz) in enumerate(NEIGH):
                    wv = bp.get(x + dx, y + height, z + dz)
                    if wv and B.SHAPE[wv] == "cube" and B.OPAQUE[wv] and not (x0 <= x + dx <= x1 and z0 <= z + dz <= z1):
                        cells.append((x, z, (f + 2) & 3))
        stairs = getattr(self, "stair_cells", set())
        floors = getattr(self, "floors", 1)
        cells = [c for c in cells if not any((c[0], k, c[1]) in stairs for k in range(floors + 1))]
        self.rng.shuffle(cells)
        used = set()
        placed = 0
        for (x, z, face) in cells:
            if placed >= n:
                break
            if (x, z) in used or bp.get(x, y + height, z) not in (None, 0):
                continue
            bp.set(x, y + height, z, block, face)
            if text:
                bp.tile(x, y + height, z, {"type": "sign", "text": text})
            used.update({(x, z), (x + 1, z), (x - 1, z), (x, z + 1), (x, z - 1)})
            placed += 1
        return placed

    def _on_top(self, r, y, block):
        """Something small set down on a piece of furniture placed by _place_item (a cup on a counter)."""
        if r:
            x, z, _ = r
            if self.bp.get(x, y + 2, z) in (None, 0):
                self.bp.set(x, y + 2, z, block)

    # ------------------------------------------------------------------ the rooms
    def _cafe_room(self, x0, z0, x1, z1, y, plan, stations):
        """A coffee house: the barista's counter across the back with the espresso machine behind it and the menu above,
        a bar of stools along the front windows, café tables with cups, a reading corner, plants and low warm lights."""
        res = self._counter_row(x0, z0, x1, z1, y, plan, back=2)
        cz = None
        if res:
            cz, run = res
            for x in range(x0, x1 + 1):                 # the queue in front of the counter stays clear
                if plan.free(x, cz - 1):
                    plan.mark(x, cz - 1, "res")
            for x in run[1:]:
                if self.rng.random() < 0.5 and self.bp.get(x, y + 2, cz) in (None, 0):
                    self.bp.set(x, y + 2, cz, b("coffee_cup"))
            for st in list(stations):
                self._place_station(st, x0, cz + 1, x1, z1, y, plan, stations)
            # the back bar: cups ready on a counter, a sack of beans
            self._on_top(self._place_item(plan, x0, cz + 1, x1, z1, y, b("counter"), kind="counter_k"), y, b("coffee_cup"))
            self._place_item(plan, x0, cz + 1, x1, z1, y, b("barrel"), kind="pantry", need_stand=False)
            self._menu_board(x0, z1, x1, y, menu_text(self.spec.get("store_id") or "coffee_shop", "Today"),
                             prefer=run[len(run) // 2])
        else:
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        top_z = (cz - 2) if cz is not None else z1
        self._window_bar(x0, z0, x1, top_z, y, plan)
        self._cafe_tables(x0, z0 + 1, x1, top_z, y, plan, max_n=6)
        if self.tier >= 2:
            self._place_item(plan, x0, z0, x1, top_z, y, b("bookshelf"), kind="bookshelf")
        if self.p.get("sofa") and self.tier >= 2:
            self._place_item(plan, x0, z0, x1, top_z, y, self.p["sofa"], kind="seat", block_kind="sofa")
        for _ in range(2):
            self._place_item(plan, x0, z0, x1, z1, y, b("potted_plant"), kind="decor", need_stand=False)
        self._wall_hang(x0, z0, x1, top_z, y, b("painting"), height=2, n=1 if self.tier < 2 else 2)

    def _noodle_room(self, x0, z0, x1, z1, y, plan, stations):
        """A noodle bar: the chef works the station behind a long counter, customers sit on stools along it; a couple of
        small tables, the menu above the pass, paper lanterns overhead."""
        res = self._counter_row(x0, z0, x1, z1, y, plan, back=2, block=b("counter"))
        cz = None
        if res:
            cz, run = res
            mid = run[len(run) // 2]
            for x in run:
                if x != mid:
                    self._seat_at(plan, x, cz - 1, y, b("bar_stool"), S_, table=(x, y + 1, cz), bar=True)
            for st in list(stations):
                self._place_station(st, x0, cz + 1, x1, z1, y, plan, stations)
            self._place_item(plan, x0, cz + 1, x1, z1, y, b("stove"), kind="stove")
            self._place_item(plan, x0, cz + 1, x1, z1, y, b("barrel"), kind="pantry", need_stand=False)
            self._menu_board(x0, z1, x1, y, menu_text(self.spec.get("store_id") or "noodle_bar", None), prefer=mid)
        else:
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        top_z = (cz - 2) if cz is not None else z1
        self._cafe_tables(x0, z0, x1, top_z, y, plan, table=b("table"), chair=b("stool"), cups=False, max_n=3)
        self._place_item(plan, x0, z0, x1, z1, y, b("potted_plant"), kind="decor", need_stand=False)
        self._wall_hang(x0, z0, x1, z1, y, b("banner"), height=2, n=1)

    def _arcade_room(self, x0, z0, x1, z1, y, plan, stations):
        """An arcade: the keeper's cabinet and token counter near the door, rows of glowing cabinets facing the aisles,
        neon strips on the walls."""
        bp = self.bp
        for st in list(stations):
            self._place_station(st, x0, z0, x1, min(z1, z0 + 3), y, plan, stations)
        for st in list(stations):
            self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        self._place_item(plan, x0, z0, x1, min(z1, z0 + 3), y, b("vending_machine"), kind="vending")
        cab = B.STATIONS.get("arcade_cabinet")
        games = 0
        for _ in range(12):
            r = self._place_item(plan, x0, z0, x1, z1, y, cab, kind="game")
            if not r:
                break
            x, z, face = r
            # a playable cabinet (a station block with its own state) - but not a job: only the keeper's is a station
            bp.tile(x, y + 1, z, {"type": "station", "station": "arcade_cabinet", "tier": 1, "owner": None, "inv": []})
            games += 1
        neon = [B.NEON[c] for c in ("pink", "cyan", "purple", "blue") if c in B.NEON]
        for k, blk in enumerate(neon):
            self._wall_hang(x0, z0, x1, z1, y, blk, height=3, n=1)
        return games

    def _konbini_room(self, x0, z0, x1, z1, y, plan, stations):
        """A convenience store: the cashier's counter by the door, aisles of shelving with goods on top, drinks fridges
        along the back wall, bright panels overhead."""
        bp = self.bp
        for st in list(stations):
            self._place_station(st, x0, z0, x1, min(z1, z0 + 2), y, plan, stations)
        for st in list(stations):
            self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        for _ in range(4):
            if not self._place_item(plan, x0, max(z0, z1 - 1), x1, z1, y, b("vending_machine"), kind="display"):
                break
        goods = [b("book_pile"), b("coffee_cup"), b("potted_plant"), b("book_pile"), b("coffee_cup")]
        for gx in range(x0 + 1, x1, 3):
            for gz in range(z0 + 3, z1 - 1):
                if not plan.free(gx, gz):
                    continue
                before = plan.reach()
                if not self._fits(plan, before, [(gx, gz)]):
                    continue
                self._put(plan, gx, gz, y + 1, b("counter"))
                bp.anchor("display", gx, y + 1, gz, block=b("counter"))
                if self.rng.random() < 0.7:
                    bp.set(gx, y + 2, gz, self.rng.choice(goods))

    def _gallery_room(self, x0, z0, x1, z1, y, plan, stations):
        """A museum gallery: relics on plinths down the middle, paintings and banners on the walls, benches to sit and
        look, the curator's desk near the entrance."""
        bp = self.bp
        for st in list(stations):
            self._place_station(st, x0, z0, x1, min(z1, z0 + 3), y, plan, stations)
        for st in list(stations):
            self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        relics = [b("ancient_glyphs"), b("jade_block"), b("crystal"), b("ancient_trim"), b("gold_block"), b("ancient_pillar"),
                  b("statue"), b("rune_lamp")]
        self.rng.shuffle(relics)
        k = 0
        for gz in range(z0 + 2, z1, 3):
            for gx in range(x0 + 2, x1 - 0, 3):
                if not plan.free(gx, gz):
                    continue
                before = plan.reach()
                if not self._fits(plan, before, [(gx, gz)]):
                    continue
                self._put(plan, gx, gz, y + 1, b("polished_granite"))
                bp.set(gx, y + 2, gz, relics[k % len(relics)])
                bp.anchor("exhibit", gx, y + 2, gz, block=relics[k % len(relics)])
                k += 1
        for _ in range(2):
            r = self._place_item(plan, x0, z0, x1, z1, y, b("bench"), kind="seat", face_in=True)
            if not r:
                break
            bp.anchors[-1]["audience"] = True
        self._wall_hang(x0, z0, x1, z1, y, b("painting"), height=2, n=4)
        self._wall_hang(x0, z0, x1, z1, y, b("banner"), height=3, n=2)

    def _lodge_room(self, x0, z0, x1, z1, y, plan, stations):
        """An explorers' lodge: the cartographer's table, chests of expedition supplies, a hearth to come home to, a long
        table where journeys are planned, maps and banners of expeditions past on the walls."""
        bp = self.bp
        for st in list(stations):
            self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        for _ in range(3):
            if not self._place_item(plan, x0, z0, x1, z1, y, b("chest"), kind="storage", supplies=True):
                break
        self._place_item(plan, x0, z0, x1, z1, y, b("fireplace"), kind="hearth", need_stand=False)
        self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
        self._place_center(plan, x0, z0, x1, z1, y, b("table"), kind="table", chairs=4)
        self._place_item(plan, x0, z0, x1, z1, y, b("barrel"), kind="pantry", need_stand=False)
        self._wall_hang(x0, z0, x1, z1, y, b("painting"), height=2, n=2)
        self._wall_hang(x0, z0, x1, z1, y, b("banner"), height=3, n=2)

    # ------------------------------------------------------------------ lights
    def _light_points(self, name, x0, z0, x1, z1):
        if name not in GRID_LIT or (x1 - x0 < 4 and z1 - z0 < 4):
            return [((x0 + x1) // 2, (z0 + z1) // 2)]
        sp = LIGHT_SPACING.get(name, 4)
        nx = max(1, (x1 - x0) // sp + 1)
        nz = max(1, (z1 - z0) // sp + 1)
        xs = [x0 + (x1 - x0) * (i + 0.5) / nx for i in range(nx)] if nx > 1 else [(x0 + x1) / 2.0]
        zs = [z0 + (z1 - z0) * (i + 0.5) / nz for i in range(nz)] if nz > 1 else [(z0 + z1) / 2.0]
        return [(int(round(x)), int(round(z))) for x in xs for z in zs]

    def _hang_light(self, x, y, z, lamp, ceiling):
        """A lamp hung under the ceiling (ceiling = y of the slab above); in a tall hall it hangs on a chain to y + 3."""
        bp = self.bp
        if bp.get(x, ceiling, z) in (None, 0):
            return False
        low = y + 3
        for yy in range(low, ceiling):
            if bp.get(x, yy, z) not in (None, 0):
                return False
        for yy in range(low + 1, ceiling):
            bp.set(x, yy, z, b("chain"))
        bp.set(x, low, z, lamp)
        return True
