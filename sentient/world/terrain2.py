"""Chunk generator, generation version 2 (version 1 is sentient.world.terrain, frozen for old saves)."""
from . import terrain as T1


class GenContext(T1.GenContext):
    version = 2


def generate(ctx, cx, cz):
    return T1.generate(ctx, cx, cz)
