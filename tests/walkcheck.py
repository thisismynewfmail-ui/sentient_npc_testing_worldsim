"""Shared voxel walkability checker for blueprint tests (mirrors NPC nav rules)."""
import sys
from collections import deque
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sentient.world import blocks as B
DIRS = B.DIRS

def mk(bp, ground):
    blocks = bp.blocks
    def blk(x, y, z):
        v = blocks.get((x, y, z))
        if v is not None:
            return v[0], v[1]
        return (ground if y <= 0 else 0), 0
    return blk

def passable(bid):
    if bid == 0: return True
    if not B.SOLID[bid]: return True
    return B.SHAPE[bid] in ('door', 'carpet', 'layer', 'gate')

def support(bid):
    return bid != 0 and B.SOLID[bid] and B.SHAPE[bid] not in ('door', 'carpet', 'layer', 'fence', 'wall', 'pane', 'gate') \
        or (bid != 0 and B.SHAPE[bid] == 'liquid' and False)

def reach(bp, start, ground):
    blk = mk(bp, ground)
    xs = [k[0] for k in bp.blocks]; zs = [k[2] for k in bp.blocks]; ys = [k[1] for k in bp.blocks]
    X0, X1, Z0, Z1, Y0, Y1 = min(xs) - 4, max(xs) + 4, min(zs) - 4, max(zs) + 4, min(ys) - 1, max(ys) + 2
    def st(x, y, z):
        return passable(blk(x, y, z)[0]) and passable(blk(x, y + 1, z)[0]) and support(blk(x, y - 1, z)[0])
    seen = {start}
    dq = deque([start])
    while dq:
        x, y, z = dq.popleft()
        for f, (dx, dz) in enumerate(DIRS):
            nx, nz = x + dx, z + dz
            if not (X0 <= nx <= X1 and Z0 <= nz <= Z1):
                continue
            cands = []
            if st(nx, y, nz):
                cands.append((nx, y, nz))
            b0, m0 = blk(nx, y, nz)
            if B.SHAPE[b0] == 'stairs' and (m0 & 3) == f and st(nx, y + 1, nz) and passable(blk(x, y + 2, z)[0]):
                cands.append((nx, y + 1, nz))
            # stepping down onto a stair that descends in this direction, or dropping 1-2
            for dy in (1, 2):
                if st(nx, y - dy, nz) and all(passable(blk(nx, y - k, nz)[0]) for k in range(0, dy)):
                    cands.append((nx, y - dy, nz)); break
            for c in cands:
                if c not in seen and Y0 <= c[1] <= Y1:
                    seen.add(c); dq.append(c)
    return seen, st

def check(bp, ground=None):
    ground = ground or B.bid('grass')
    errs = []
    doors = [a for a in bp.anchors if a['kind'] == 'door' and a.get('main')] or [a for a in bp.anchors if a['kind'] == 'door']
    if not doors:
        return ['no main door'], None
    start = tuple(doors[0]['outside'])
    R, st = reach(bp, start, ground)
    if not st(*start):
        errs.append(f'door outside not standable {start}')
    for a in bp.anchors:
        for key in ('stand', 'customer'):
            if key in a:
                p = tuple(a[key])
                if not st(*p):
                    errs.append(f"{a['kind']} {key} not standable at {p}")
                elif p not in R:
                    errs.append(f"{a['kind']} {key} unreachable at {p}")
    return errs, R
