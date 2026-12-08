"""Stores come from profession blocks: a building with a door and a profession block in it IS that store.

    python tests/test_stores.py              (creates a small world in a temporary folder; about half a minute)

Checks: a butcher's block put into a house turns it into a butchery, someone from town who needs work is
hired for it and the market stocks the shop; it can only be used standing beside it (not from across the
room); taking the block out closes the store and frees the worker; a room built from scratch (walls, roof,
door) becomes a bakery when an oven goes in, a roofless pen does not; the new store survives save/reload.
Exits with status 1 if a check fails.
"""
import sys, os, json, time, math, shutil, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


class FakeWS:
    def __init__(self): self.msgs = []
    def send_json(self, m): self.msgs.append(json.loads(json.dumps(m)))
    def send_text(self, t): self.msgs.append(json.loads(t))
    def notes(self): return [m.get('text') for m in self.msgs if m.get('t') == 'notify']


def main():
    from sentient.app import App
    from sentient.world import blocks as B
    from sentient.items import items as I
    data = tempfile.mkdtemp(prefix='stores_')
    app = App(ROOT, data)
    app.settings['llm']['endpoint'] = 'http://127.0.0.1:9/v1'
    app.llm.configure()
    app.new_world({'name': 'Stores', 'seed': 31337, 'size': 2048})
    while not (app.job.get('done') or app.job.get('error')):
        time.sleep(0.2)
    assert not app.job.get('error'), app.job
    s = app.session
    s.stop()
    ws = FakeWS(); conn = app.connect(ws)
    s._handle(conn, {'t': 'join'})
    p = s.player
    w = s.world
    reg = s.townreg
    ok = True
    def check(cond, msg):
        nonlocal ok
        print(('ok   ' if cond else 'FAIL ') + msg)
        ok = ok and cond
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    for dx in range(-4, 5):
        for dz in range(-4, 5):
            w.request(cx + dx, cz + dz)
    for dx in range(-4, 5):
        for dz in range(-4, 5):
            w.wait_chunk(cx + dx, cz + dz, 30)
    for _ in range(5):
        s._tick(0.05)
    tid = reg.town_at(p.pos[0], p.pos[2])['id']
    # ---- 1) a house becomes a butchery when a butcher's block goes in
    houses = [e for e in reg.buildings[tid] if e['kind'] in ('house', 'farmhouse') and e['status'] == 'built' and not e.get('store')
              and math.hypot((e['x0'] + e['x1']) / 2 - p.pos[0], (e['z0'] + e['z1']) / 2 - p.pos[2]) < 55]
    check(bool(houses), 'a house near the start (%d)' % len(houses))
    e = houses[0]
    # a free floor cell inside, with room to stand beside it
    from sentient.ai import nav
    spot = None
    for r in e.get('rooms', []):
        for x in range(r['x0'], r['x1'] + 1):
            for z in range(r['z0'], r['z1'] + 1):
                y = r['y']
                if w.get(x, y, z) == 0 and w.get(x, y + 1, z) == 0 and nav.node_ok(w, x, y, z) and B.SOLID[w.get(x, y - 1, z)]:
                    if any(nav.node_ok(w, x + dx, y, z + dz) for dx, dz in B.DIRS):
                        spot = (x, y, z)
                        break
            if spot: break
        if spot: break
    check(spot is not None, 'a free floor cell in %s at %s' % (e['key'], spot))
    unemployed0 = sum(1 for nid in s.npcs.by_town.get(tid, []) if s.npcs.index.get(nid, {}).get('alive') and not s.npcs.index[nid].get('job') and s.npcs.index[nid].get('age', 0) >= 18)
    bid = B.bid('butcher_block')
    s.place_block(spot[0], spot[1], spot[2], bid, {'k': 'butcher_block', 'n': 1}, 0.0, 1, actor=('npc', 'test'), actor_pos=None)
    check(e.get('store') == 'butchery', 'the house is now a %s (%s)' % (e.get('store'), e.get('label')))
    st = [a for a in e['anchors'] if a['k'] == 'station' and a['p'] == list(spot)]
    check(len(st) == 1 and st[0].get('s'), 'the station anchor has a place to stand: %s' % (st[0].get('s') if st else None))
    worker = st[0].get('owner') if st else None
    check(worker is not None or unemployed0 == 0, 'someone was hired: %s (unemployed before: %d)' % (worker, unemployed0))
    if worker:
        rec = s.npcs.active[worker].d if worker in s.npcs.active else s.npcs.load_record(worker)
        check(rec['job'] and rec['job']['key'] == e['key'] and rec['job']['station'] == 'butcher_block', 'their job is the butcher block (%s)' % rec.get('profession'))
    shop = s.economy.store(e['key'])
    check(shop is not None and shop['type'] == 'butchery' and len(shop['inv']) > 0, 'the market opened a butchery with %d goods' % (len(shop['inv']) if shop else 0))
    # ---- 2) using it from across the room is refused, beside it works
    p.pos = [spot[0] + 0.5 + 4.0, spot[1], spot[2] + 0.5]
    n0 = len(ws.msgs)
    s._handle(conn, {'t': 'use_block', 'x': spot[0], 'y': spot[1], 'z': spot[2]})
    far = [m for m in ws.msgs[n0:] if m.get('t') in ('station', 'station_open', 'container')]
    check(not far and any('Step up' in (m.get('text') or '') for m in ws.msgs[n0:]), 'too far: "%s"' % ([m.get('text') for m in ws.msgs[n0:] if m.get('t') == 'notify'][:1]))
    sx, sy, sz = st[0]['s']
    p.pos = [sx + 0.5, sy, sz + 0.5]
    n0 = len(ws.msgs)
    s._handle(conn, {'t': 'use_block', 'x': spot[0], 'y': spot[1], 'z': spot[2]})
    kinds = [m.get('t') for m in ws.msgs[n0:]]
    check(any(k not in ('notify',) for k in kinds) and not any('Step up' in (m.get('text') or '') for m in ws.msgs[n0:]), 'beside it, it opens: %s' % kinds[:4])
    # ---- 3) taking it out closes the store and frees the worker
    s.break_block(spot[0], spot[1], spot[2], cause=('player', p.id), actor_pos=p.pos)
    check(e.get('store') is None, 'store closed after the block is removed')
    if worker:
        rec = s.npcs.active[worker].d if worker in s.npcs.active else s.npcs.load_record(worker)
        check(not rec.get('job'), 'the worker lost that job')
    # ---- 4) a player-built room with a door becomes a store
    ox, oz = int(p.pos[0]) + 30, int(p.pos[2]) + 30
    gy = w.surface_y(ox + 2, oz + 2)
    plank = B.bid('planks_oak')
    door = 'door_wood'
    fy = gy + 1
    for x in range(ox, ox + 6):
        for z in range(oz, oz + 6):
            w.set(x, fy - 1, z, plank, 0)
            for y in range(fy, fy + 4):
                edge = x in (ox, ox + 5) or z in (oz, oz + 5)
                w.set(x, y, z, plank if (edge or y == fy + 3) else 0, 0)
    # door in the middle of the front wall (lower and upper halves)
    dbid = B.bid(door)
    w.set(ox + 2, fy, oz, dbid, 0)
    w.set(ox + 2, fy + 1, oz, dbid, 16)
    n_before = len(reg.buildings.get(tid, [])) + sum(len(v) for k, v in reg.buildings.items() if k != tid)
    s.place_block(ox + 2, fy, oz + 3, B.bid('bakery_oven'), {'k': 'bakery_oven', 'n': 1}, 0.0, 1, actor=('player', p.id), actor_pos=None)
    room = reg.building_at(ox + 2, oz + 3)
    check(room is not None and room.get('player_room') and room.get('store') == 'bakery', 'the built room is now a %s (%s)' % (room and room.get('store'), room and room.get('key')))
    check(room is not None and any(a['k'] == 'door' for a in room['anchors']), 'the room knows its door')
    # a roofless pen is not a building
    ox2 = ox + 12
    gy2 = w.surface_y(ox2 + 2, oz + 2); fy2 = gy2 + 1
    for x in range(ox2, ox2 + 6):
        for z in range(oz, oz + 6):
            for y in range(fy2, fy2 + 3):
                edge = x in (ox2, ox2 + 5) or z in (oz, oz + 5)
                w.set(x, y, z, plank if edge else 0, 0)
    w.set(ox2 + 2, fy2, oz, dbid, 0); w.set(ox2 + 2, fy2 + 1, oz, dbid, 16)
    ws.msgs.clear()
    s.place_block(ox2 + 2, fy2, oz + 3, B.bid('bakery_oven'), {'k': 'bakery_oven', 'n': 1}, 0.0, 1, actor=('player', p.id), actor_pos=None)
    check(reg.building_at(ox2 + 2, oz + 3) is None, 'a roofless pen does not become a store')
    # ---- 5) the store survives a save and reload
    reg.save()
    reg.buildings = {}; reg.restore()
    room2 = reg.building_at(ox + 2, oz + 3)
    check(room2 is not None and room2.get('store') == 'bakery', 'the room store persists through save/restore')
    print('ALL OK' if ok else 'SOME CHECKS FAILED')
    try:
        app.unload()
    except Exception:
        pass
    shutil.rmtree(data, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
