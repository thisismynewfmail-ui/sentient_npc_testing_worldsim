"""Seeded gradient noise (improved Perlin) in 2D and 3D with fractal helpers.

Pure Python, written for speed with local variable caching. Output is roughly
in [-1, 1].
"""
import math
import random

_G2 = [(1, 1), (-1, 1), (1, -1), (-1, -1), (1, 0), (-1, 0), (0, 1), (0, -1)]
_G3 = [(1, 1, 0), (-1, 1, 0), (1, -1, 0), (-1, -1, 0),
       (1, 0, 1), (-1, 0, 1), (1, 0, -1), (-1, 0, -1),
       (0, 1, 1), (0, -1, 1), (0, 1, -1), (0, -1, -1),
       (1, 1, 0), (-1, 1, 0), (0, -1, 1), (0, -1, -1)]


class Perlin:
    __slots__ = ("p", "gx", "gz", "seed")

    def __init__(self, seed):
        self.seed = seed
        r = random.Random(seed)
        p = list(range(256))
        r.shuffle(p)
        self.p = p + p
        self.gx = [g[0] for g in _G2]
        self.gz = [g[1] for g in _G2]

    def noise2(self, x, y):
        p = self.p
        xi = math.floor(x)
        yi = math.floor(y)
        xf = x - xi
        yf = y - yi
        X = xi & 255
        Y = yi & 255
        u = xf * xf * xf * (xf * (xf * 6 - 15) + 10)
        v = yf * yf * yf * (yf * (yf * 6 - 15) + 10)
        gx = self.gx
        gz = self.gz
        a = p[X] + Y
        b = p[X + 1] + Y
        h = p[a] & 7
        n00 = gx[h] * xf + gz[h] * yf
        h = p[b] & 7
        n10 = gx[h] * (xf - 1) + gz[h] * yf
        h = p[a + 1] & 7
        n01 = gx[h] * xf + gz[h] * (yf - 1)
        h = p[b + 1] & 7
        n11 = gx[h] * (xf - 1) + gz[h] * (yf - 1)
        nx0 = n00 + u * (n10 - n00)
        nx1 = n01 + u * (n11 - n01)
        return (nx0 + v * (nx1 - nx0)) * 1.25

    def noise3(self, x, y, z):
        p = self.p
        xi = math.floor(x)
        yi = math.floor(y)
        zi = math.floor(z)
        xf = x - xi
        yf = y - yi
        zf = z - zi
        X = xi & 255
        Y = yi & 255
        Z = zi & 255
        u = xf * xf * xf * (xf * (xf * 6 - 15) + 10)
        v = yf * yf * yf * (yf * (yf * 6 - 15) + 10)
        w = zf * zf * zf * (zf * (zf * 6 - 15) + 10)
        A = p[X] + Y
        AA = p[A] + Z
        AB = p[A + 1] + Z
        B = p[X + 1] + Y
        BA = p[B] + Z
        BB = p[B + 1] + Z
        g = _G3

        def gr(hh, a, b, c):
            t = g[hh & 15]
            return t[0] * a + t[1] * b + t[2] * c

        x1 = xf - 1
        y1 = yf - 1
        z1 = zf - 1
        n000 = gr(p[AA], xf, yf, zf)
        n100 = gr(p[BA], x1, yf, zf)
        n010 = gr(p[AB], xf, y1, zf)
        n110 = gr(p[BB], x1, y1, zf)
        n001 = gr(p[AA + 1], xf, yf, z1)
        n101 = gr(p[BA + 1], x1, yf, z1)
        n011 = gr(p[AB + 1], xf, y1, z1)
        n111 = gr(p[BB + 1], x1, y1, z1)
        nx00 = n000 + u * (n100 - n000)
        nx10 = n010 + u * (n110 - n010)
        nx01 = n001 + u * (n101 - n001)
        nx11 = n011 + u * (n111 - n011)
        nxy0 = nx00 + v * (nx10 - nx00)
        nxy1 = nx01 + v * (nx11 - nx01)
        return nxy0 + w * (nxy1 - nxy0)

    def fbm2(self, x, y, octaves=4, lac=2.0, gain=0.5):
        amp = 1.0
        freq = 1.0
        total = 0.0
        norm = 0.0
        n2 = self.noise2
        for i in range(octaves):
            total += n2(x * freq + i * 17.31, y * freq - i * 9.17) * amp
            norm += amp
            amp *= gain
            freq *= lac
        return total / norm

    def ridged2(self, x, y, octaves=4, lac=2.0, gain=0.5):
        amp = 1.0
        freq = 1.0
        total = 0.0
        norm = 0.0
        n2 = self.noise2
        for i in range(octaves):
            n = 1.0 - abs(n2(x * freq + i * 31.7, y * freq + i * 11.3))
            total += n * n * amp
            norm += amp
            amp *= gain
            freq *= lac
        return total / norm

    def fbm3(self, x, y, z, octaves=3, lac=2.0, gain=0.5):
        amp = 1.0
        freq = 1.0
        total = 0.0
        norm = 0.0
        for i in range(octaves):
            total += self.noise3(x * freq, y * freq, z * freq) * amp
            norm += amp
            amp *= gain
            freq *= lac
        return total / norm
