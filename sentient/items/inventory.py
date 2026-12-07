"""Inventories: fixed-size slot lists of item instances (or None).

Two instances stack when they share key and every distinguishing property
(quality, genome, colour, custom name, text, owner...).  Tools and other
stack-1 items never stack.
"""
import copy

from . import items as I

_NONSTACK_KEYS = ("k", "n")


def same_kind(a, b):
    if a is None or b is None:
        return False
    if a["k"] != b["k"]:
        return False
    if I.stack_size(a["k"]) <= 1:
        return False
    ka = {k: v for k, v in a.items() if k not in _NONSTACK_KEYS}
    kb = {k: v for k, v in b.items() if k not in _NONSTACK_KEYS}
    return ka == kb


class Inventory:
    def __init__(self, size=36, slots=None):
        self.size = size
        self.slots = list(slots) if slots is not None else [None] * size
        if len(self.slots) < size:
            self.slots += [None] * (size - len(self.slots))
        self.version = 0

    def _touch(self):
        self.version += 1

    def count(self, key, pred=None):
        n = 0
        for s in self.slots:
            if s and s["k"] == key and (pred is None or pred(s)):
                n += s["n"]
        return n

    def has(self, key, n=1):
        return self.count(key) >= n

    def find(self, key):
        for i, s in enumerate(self.slots):
            if s and s["k"] == key:
                return i
        return -1

    def find_tag(self, tag):
        for i, s in enumerate(self.slots):
            if s:
                d = I.get(s["k"])
                if d and tag in d["tags"]:
                    return i
        return -1

    def add(self, inst, prefer=None):
        """Add an instance; returns the leftover instance (None when everything fitted)."""
        if inst is None or inst["n"] <= 0:
            return None
        inst = dict(inst)
        maxs = I.stack_size(inst["k"]) if not inst["k"].startswith("cloth:") else 1
        order = list(range(self.size))
        if prefer is not None:
            order = list(prefer) + [i for i in order if i not in prefer]
        # merge into existing stacks first
        if maxs > 1:
            for i in order:
                s = self.slots[i]
                if s and same_kind(s, inst) and s["n"] < maxs:
                    take = min(maxs - s["n"], inst["n"])
                    s["n"] += take
                    inst["n"] -= take
                    if inst["n"] <= 0:
                        self._touch()
                        return None
        for i in order:
            if self.slots[i] is None:
                take = min(maxs, inst["n"])
                ni = dict(inst)
                ni["n"] = take
                self.slots[i] = ni
                inst["n"] -= take
                if inst["n"] <= 0:
                    self._touch()
                    return None
        self._touch()
        return inst if inst["n"] > 0 else None

    def can_add(self, inst):
        test = Inventory(self.size, copy.deepcopy(self.slots))
        return test.add(inst) is None

    def remove(self, key, n=1, pred=None):
        """Remove n items of key; returns list of removed instances (empty if not enough)."""
        if self.count(key, pred) < n:
            return []
        out = []
        for i in range(self.size - 1, -1, -1):
            s = self.slots[i]
            if s and s["k"] == key and (pred is None or pred(s)):
                take = min(s["n"], n)
                part = dict(s)
                part["n"] = take
                out.append(part)
                s["n"] -= take
                n -= take
                if s["n"] <= 0:
                    self.slots[i] = None
                if n <= 0:
                    break
        self._touch()
        return out

    def take_slot(self, i, n=None):
        s = self.slots[i]
        if s is None:
            return None
        if n is None or n >= s["n"]:
            self.slots[i] = None
            self._touch()
            return s
        part = dict(s)
        part["n"] = n
        s["n"] -= n
        self._touch()
        return part

    def put_slot(self, i, inst):
        """Put inst into slot i; returns what was displaced/left over."""
        s = self.slots[i]
        if inst is None:
            return None
        if s is None:
            maxs = I.stack_size(inst["k"]) if not inst["k"].startswith("cloth:") else 1
            if inst["n"] <= maxs:
                self.slots[i] = inst
                self._touch()
                return None
            part = dict(inst)
            part["n"] = maxs
            self.slots[i] = part
            rest = dict(inst)
            rest["n"] -= maxs
            self._touch()
            return rest
        if same_kind(s, inst):
            maxs = I.stack_size(inst["k"])
            take = min(maxs - s["n"], inst["n"])
            s["n"] += take
            inst = dict(inst)
            inst["n"] -= take
            self._touch()
            return inst if inst["n"] > 0 else None
        # swap
        self.slots[i] = inst
        self._touch()
        return s

    def move(self, a, b, n=None):
        """Move (part of) slot a onto slot b (merging or swapping)."""
        if a == b or not (0 <= a < self.size and 0 <= b < self.size):
            return
        src = self.take_slot(a, n)
        if src is None:
            return
        rest = self.put_slot(b, src)
        if rest is not None:
            if self.slots[a] is None:
                self.slots[a] = rest
            else:
                left = self.add(rest)
                if left:
                    self.slots[a] = left if self.slots[a] is None else self.slots[a]
        self._touch()

    def items(self):
        return [s for s in self.slots if s]

    def total_value(self):
        from .clothing import value_of as cval
        v = 0.0
        for s in self.slots:
            if s:
                v += (cval(s) if s["k"].startswith("cloth:") else I.value_of(s)) * s["n"]
        return v

    def to_json(self):
        return {"size": self.size, "slots": self.slots}

    @classmethod
    def from_json(cls, d):
        return cls(d.get("size", 36), d.get("slots"))
