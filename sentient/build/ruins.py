"""Ruin a blueprint the way time and war do it, so the result stands up.

Upper storeys and roofs go first (the higher a block, the likelier it is gone), wood rots, stone weathers to moss;
furniture is looted or smashed.  Then everything that no longer rests on the ground through other blocks comes
down: a block can only stay if a chain of solid blocks connects it to the foundations.  Part of what falls lies as
rubble at the foot of the walls.  Finally the place is overgrown - moss and leaf litter on the floors, vines down
the walls.  No floating blocks, ever (tests/test_buildings.py checks it).
"""
from collections import deque

from ..world import blocks as B

b = B.bid
N6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
WOODY = ("planks", "log", "timber", "thatch", "roof_shingle", "door")
MOSSY = {}


def _mossy_of(bid):
    if not MOSSY:
        MOSSY.update({b("stone_bricks"): b("mossy_stone_bricks"), b("cobblestone"): b("mossy_cobblestone"),
                      b("ancient_bricks"): b("ancient_bricks_mossy"), b("bricks"): b("dirty_bricks")})
    return MOSSY.get(bid)


def _cracked_of(bid):
    if bid == b("stone_bricks"):
        return b("cracked_stone_bricks")
    if bid == b("ancient_bricks"):
        return b("ancient_bricks_cracked")
    return None


def supports(bid):
    """Does this block hold up what rests on it (and pass support on to its neighbours)?"""
    return bid > 0 and B.SOLID[bid] and B.SHAPE[bid] not in ("door",)


def collapse(bp, rng, top=None, keep=("door",), overgrow=True, decay=1.0):
    """Ruin `bp` in place.  `decay` scales how much is lost (1.0: a ruin centuries old)."""
    blocks = bp.blocks
    top = max(1, top or bp.top)
    # 1) time and looting
    for key in list(blocks.keys()):
        bid_, meta, ph = blocks[key]
        if bid_ == 0:
            continue
        x, y, z = key
        r = rng.random()
        hf = max(0.0, y) / top
        name = B.BLOCKS[bid_]["name"]
        if y > 0 and r < (0.13 + hf * 0.6) * decay:
            blocks[key] = (0, 0, ph)
            continue
        if B.FURNITURE[bid_] is not None or B.IS_STATION[bid_] or B.IS_DOOR[bid_] or \
                B.SHAPE[bid_] in ("bed", "torch", "lantern", "hanging", "sign", "chair", "table", "stool", "bench", "pew", "sofa",
                                  "cup", "candle", "chain"):
            blocks[key] = (0, 0, ph) if r < 0.85 else (b("crate"), 0, ph)
            continue
        if name.startswith(WOODY) and r < 0.35 * decay and y > 0:
            blocks[key] = (0, 0, ph)                  # rotted through
            continue
        m = _mossy_of(bid_)
        if m and r < 0.55:
            blocks[key] = (m, 0, ph)
        elif r > 0.85:
            c = _cracked_of(bid_)
            if c:
                blocks[key] = (c, 0, ph)
    # 2) what is no longer held up comes down
    solid = {k for k, v in blocks.items() if supports(v[0])}
    grounded = set()
    dq = deque()
    for k in solid:
        if k[1] <= 0:
            grounded.add(k)
            dq.append(k)
    while dq:
        x, y, z = dq.popleft()
        for dx, dy, dz in N6:
            n = (x + dx, y + dy, z + dz)
            if n in solid and n not in grounded:
                grounded.add(n)
                dq.append(n)
    fallen = [k for k in solid if k not in grounded]
    # the lowest supported surface of every column (to lay rubble on)
    floor_of = {}
    for (x, y, z) in grounded:
        if y >= floor_of.get((x, z), -99):
            if (x, y + 1, z) not in grounded:
                floor_of[(x, z)] = max(floor_of.get((x, z), -99), y)
    for k in fallen:
        bid_, meta, ph = blocks[k]
        blocks[k] = (0, 0, ph)
    rubble_mats = [b("mossy_cobblestone"), b("cobblestone"), b("gravel")]
    for k in fallen:
        if rng.random() > 0.22:
            continue
        x, _, z = k
        fy = floor_of.get((x, z))
        if fy is None:
            continue
        cell = (x, fy + 1, z)
        if blocks.get(cell, (0, 0, 0))[0] == 0 and cell not in grounded:
            mat = rng.choice(rubble_mats)
            blocks[cell] = (mat, 0, blocks.get(k, (0, 0, 0))[2])
            grounded.add(cell)
    # 3) non-solid pieces need something to cling to
    alive = grounded
    for key in list(blocks.keys()):
        bid_, meta, ph = blocks[key]
        if bid_ == 0 or supports(bid_):
            continue
        x, y, z = key
        sh = B.SHAPE[bid_]
        if sh in ("carpet", "cross", "layer", "crop"):
            ok = (x, y - 1, z) in alive or y <= 0
        else:
            ok = any((x + dx, y + dy, z + dz) in alive for dx, dy, dz in N6)
        if not ok:
            blocks[key] = (0, 0, ph)
    # 4) overgrowth
    if overgrow:
        litter = [b("moss_carpet"), b("leaf_litter"), b("moss_carpet")]
        for (x, z), fy in floor_of.items():
            if rng.random() < 0.18 and blocks.get((x, fy + 1, z), (0, 0, 0))[0] == 0 and (x, fy, z) in alive:
                blocks[(x, fy + 1, z)] = (rng.choice(litter), 0, 8)
        vine = b("vine")
        for (x, y, z) in list(alive):
            if y < 2 or rng.random() > 0.06:
                continue
            for f, (dx, dz) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
                c = (x + dx, y, z + dz)
                if blocks.get(c, (0, 0, 0))[0] == 0 and c not in alive:
                    # a vine hangs on the face of this block, facing away from it
                    for k in range(rng.randint(1, 3)):
                        cc = (c[0], y - k, c[2])
                        if cc[1] < 1 or blocks.get(cc, (0, 0, 0))[0] != 0:
                            break
                        blocks[cc] = (vine, f, 8)
                    break
    bp.tiles = {}
    bp.anchors = [a for a in bp.anchors if a["kind"] in keep]
    bp._ordered = None
    return bp


def floating_blocks(bp):
    """Solid blocks of a blueprint not connected to the ground through other solid blocks (should be none)."""
    blocks = bp.blocks
    solid = {k for k, v in blocks.items() if supports(v[0])}
    seen = {k for k in solid if k[1] <= 0}
    dq = deque(seen)
    while dq:
        x, y, z = dq.popleft()
        for dx, dy, dz in N6:
            n = (x + dx, y + dy, z + dz)
            if n in solid and n not in seen:
                seen.add(n)
                dq.append(n)
    return [k for k in solid if k not in seen]
