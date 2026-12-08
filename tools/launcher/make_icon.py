"""Draw the application icon (a brass gear around a green sprout on gunmetal) as a multi-size .ico.

No imaging library needed: pixels are rasterised directly and written as 32-bit BMP icon entries.
    python make_icon.py out.ico
"""
import math
import struct
import sys


def render(size):
    px = []
    c = (size - 1) / 2.0
    R = size * 0.47
    for y in range(size):
        row = []
        for x in range(size):
            dx, dy = x - c, y - c
            r = math.hypot(dx, dy)
            a = math.atan2(dy, dx)
            col = (0, 0, 0, 0)
            # gear: ring with 10 teeth
            teeth = 0.5 + 0.5 * math.cos(a * 10)
            outer = R * (0.86 + 0.14 * (1 if teeth > 0.5 else 0))
            if r <= outer:
                shade = 0.75 + 0.25 * (1 - (dx + dy) / (2 * R + 1e-6)) * 0.5
                col = (int(176 * shade), int(141 * shade), int(87 * shade), 255)
            if r <= R * 0.70:
                g = 30 + int(12 * (1 - r / (R * 0.7)))
                col = (g, g + 6, g + 9, 255)
            if R * 0.66 < r <= R * 0.72:
                col = (110, 88, 52, 255)
            # sprout: stem and two leaves
            u, v = dx / (R * 0.7), dy / (R * 0.7)
            if abs(u) < 0.07 and -0.35 < v < 0.55:
                col = (70, 170, 80, 255)
            for sx, ang in ((-1, 0.6), (1, -0.6)):
                lu, lv = u - sx * 0.25, v + 0.25
                ru = lu * math.cos(ang) - lv * math.sin(ang)
                rv = lu * math.sin(ang) + lv * math.cos(ang)
                if (ru / 0.28) ** 2 + (rv / 0.13) ** 2 <= 1:
                    col = (90, 200, 100, 255) if ru * sx > 0 else (60, 150, 70, 255)
            if r > outer and r <= outer + 0.8:
                col = (20, 16, 12, 180)
            row.append(col)
        px.append(row)
    return px


def bmp_entry(size):
    px = render(size)
    data = bytearray()
    for y in range(size - 1, -1, -1):          # bottom-up rows
        for x in range(size):
            r, g, b, a = px[y][x]
            data += bytes((b, g, r, a))
    mask_row = ((size + 31) // 32) * 4
    mask = bytes(mask_row * size)               # alpha channel is used; AND mask all zero
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(data) + len(mask), 0, 0, 0, 0)
    return header + bytes(data) + mask


def write_ico(path, sizes=(16, 24, 32, 48, 64)):
    entries = [bmp_entry(s) for s in sizes]
    out = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    offset = 6 + 16 * len(sizes)
    for s, e in zip(sizes, entries):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(e), offset)
        offset += len(e)
    for e in entries:
        out += e
    with open(path, "wb") as f:
        f.write(out)


if __name__ == "__main__":
    write_ico(sys.argv[1] if len(sys.argv) > 1 else "icon.ico")
