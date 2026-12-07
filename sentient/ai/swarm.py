"""Cluster swarming: stigmergic cooperation between willing NPCs.

Like ants or nanobots, NPCs communicate indirectly through signals left in
the world.  Each town keeps a coarse field (4x4 block cells) of signal kinds
- build, harvest, danger, help, gather - that evaporate over time and diffuse
to neighbouring cells.  NPCs sense signals near them; those *willing* by
their tags and current meters (community spirit, diligence, courage, energy,
no urgent needs) join in and strengthen the signal, recruiting more
helpers: crews form, sites fill with builders, fields get harvested,
neighbours rush to help or flee danger.  The swarm also proposes new
communal projects (gardens, wells, farms, homes) when the town's state
calls for them, which the town registry turns into real construction.
"""
import math

from ..core.rng import clamp

KINDS = ("build", "harvest", "danger", "help", "gather")
EVAP = {"build": 0.002, "harvest": 0.004, "danger": 0.03, "help": 0.02, "gather": 0.01}


class Swarm:
    def __init__(self):
        self.fields = {}   # tid -> {(cx, cz): {kind: strength}}
        self.timer = 0.0
        self.stats = {"deposits": 0, "joins": 0}

    def deposit(self, tid, pos, kind, amount=1.0):
        f = self.fields.setdefault(tid, {})
        cell = (int(pos[0]) >> 2, int(pos[2]) >> 2)
        c = f.setdefault(cell, {})
        c[kind] = min(5.0, c.get(kind, 0.0) + amount)
        self.stats["deposits"] += 1

    def sense(self, tid, pos, kind, radius=6):
        f = self.fields.get(tid)
        if not f:
            return 0.0, None
        cx, cz = int(pos[0]) >> 2, int(pos[2]) >> 2
        best = (0.0, None)
        r = max(1, radius // 4 + 1)
        for dx in range(-r, r + 1):
            for dz in range(-r, r + 1):
                c = f.get((cx + dx, cz + dz))
                if c and c.get(kind, 0) > 0:
                    s = c[kind] / (1.0 + math.hypot(dx, dz))
                    if s > best[0]:
                        best = (s, ((cx + dx) * 4 + 2, pos[1], (cz + dz) * 4 + 2))
        return best

    def step(self, dt):
        self.timer += dt
        if self.timer < 2.0:
            return
        k = self.timer
        self.timer = 0.0
        for tid, f in list(self.fields.items()):
            dead = []
            for cell, c in f.items():
                for kind in list(c.keys()):
                    c[kind] *= (1.0 - EVAP.get(kind, 0.01)) ** k
                    if c[kind] < 0.02:
                        del c[kind]
                if not c:
                    dead.append(cell)
            for cell in dead:
                del f[cell]

    @staticmethod
    def willing(npc, kind):
        """0..1 willingness to answer a signal, from tags and current meters."""
        t = npc.tags
        b = npc.body
        urgent = max(b.hunger, b.thirst, 1 - b.energy, b.bladder)
        base = {"build": t.get("community", 0) * 0.5 + t.get("hardworking", 0) * 0.5 + (0.3 if npc.profession in ("builder", "mason", "carpenter", "laborer") else 0),
                "harvest": t.get("community", 0) * 0.4 + t.get("rustic", 0) * 0.4 + (0.5 if npc.profession == "farmer" else 0),
                "danger": npc.stats.get("courage", 0.5) * 0.7 + (0.6 if npc.profession in ("guard", "soldier") else 0) - t.get("anxious", 0) * 0.5,
                "help": t.get("empathetic", 0) * 0.6 + t.get("kind", 0) * 0.4 + (0.6 if npc.profession == "doctor" else 0),
                "gather": t.get("outgoing", 0) * 0.6 + (1 - npc.mind.needs["social"]) * 0.4}.get(kind, 0.3)
        base *= 0.4 + 0.6 * b.energy
        base -= urgent * 0.6
        if npc.age < 14 and kind in ("build", "danger"):
            base *= 0.2
        return clamp(base)

    def debug(self):
        return {"towns": len(self.fields), "cells": sum(len(f) for f in self.fields.values()), "stats": dict(self.stats),
                "top": sorted(((round(sum(c.values()), 2), tid, cell) for tid, f in self.fields.items() for cell, c in f.items()),
                              reverse=True)[:12]}
