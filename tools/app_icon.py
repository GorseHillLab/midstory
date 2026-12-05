#!/usr/bin/env python3
"""Draw Midstory's app icon, the pixel grove, into the Apple apps' asset catalogs.

The icon is a cut through a layered forest, drawn on the organizer's screen: tall pines and low shrubs sit in faint,
unlit segments, only the middle layer (the midstory) is lit, and the organizer's dark strip is the ground.

    uv run python tools/app_icon.py            # writes the three AppIcon sets under apps/apple/
    uv run python tools/app_icon.py --out DIR  # writes them under DIR instead, for a look

Standard library only. The iPhone and Watch icons are opaque squares (Apple refuses an App Store icon with an alpha
channel; the system rounds the corners, and the Watch crops to a circle, so its drawing is pulled in). The Mac icon is
the rounded square of Apple's Mac template, with a transparent margin, in every size the Mac asks for.
"""
import argparse
import json
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPLE = ROOT / "apps" / "apple"

# The 24 x 24 grid, top rows only; rows 19 to 23 are the ground. C canopy and U understory are unlit, M midstory is lit.
GRID = [
    "........................",
    ".................CC.....",
    "......C.........CCCC....",
    ".....CCC.......CCCCCC...",
    "....CCCCC.......CCCC....",
    ".....CCC.......CCCCCC...",
    "....CCCCC.....CCCCCCCC..",
    "...CCCCCCC.......CC.....",
    "......C....MM....CC.....",
    "......C...MMMM...CC..M..",
    "......C..MMMMMM..CC.MMM.",
    "......C...MMMM...CC.MMM.",
    "......C..MMMMMM..CCMMMMM",
    "......C.MMMMMMMM.CC..M..",
    "......C....MM....CC..M..",
    "......C....MM....CC..M..",
    "...U..C....MM..U.CC..M..",
    "..UUU.C.UU.MM.UUUCC..M..",
    ".UUUUUCUUUUMMUUUUCCUUMU.",
]
CELLS = 24
GROUND_ROW = len(GRID)

# The organizer's Classic theme (midstory/lookout/static/lookout.css): screen, ink and strip.
SCREEN = (0xC7, 0xCD, 0xBE)
INK = (0x22, 0x28, 0x1E)
STRIP = (0x2C, 0x31, 0x28)
UNLIT = tuple(round(s + (i - s) * 0.38) for s, i in zip(SCREEN, INK))
COLOURS = {"C": UNLIT, "U": UNLIT, "M": INK}

WATCH_ZOOM = 0.84          # the Watch shows the icon in a circle: pull the drawing in so no tree is cut off
MAC_INSET, MAC_RADIUS = 100, 185.4   # Apple's Mac icon template: an 824-pixel rounded square on a 1024 canvas
MAC_SIZES = (16, 32, 128, 256, 512)


def art(size, inset=0, zoom=1.0):
    """RGB bytes of the grove, size x size, drawn in [inset, size - inset) and zoomed about the centre."""
    buf = bytearray(bytes(SCREEN) * (size * size))
    span, centre = size - 2 * inset, size / 2

    def edge(i):
        return round(centre + (inset + i * span / CELLS - centre) * zoom)

    def fill(x0, y0, x1, y1, colour):
        x0, x1 = max(0, x0), min(size, x1)
        run = bytes(colour) * (x1 - x0)
        for y in range(max(0, y0), min(size, y1)):
            buf[(y * size + x0) * 3:(y * size + x1) * 3] = run

    fill(0, edge(GROUND_ROW), size, size, STRIP)
    for r, row in enumerate(GRID):
        x = 0
        while x < CELLS:
            ch = row[x]
            if ch in COLOURS:
                start = x
                while x < CELLS and row[x] == ch:
                    x += 1
                fill(edge(start), edge(r), edge(x), edge(r + 1), COLOURS[ch])
            else:
                x += 1
    return buf


def rounded_alpha(size, inset, radius, samples=4):
    """Alpha bytes of a rounded square, with smoothed corners."""
    lo, hi = inset, size - inset
    alpha = bytearray(size * size)
    for y in range(lo, hi):
        alpha[y * size + lo:y * size + hi] = b"\xff" * (hi - lo)
    corners = ((lo + radius, lo + radius), (hi - radius, lo + radius), (lo + radius, hi - radius), (hi - radius, hi - radius))
    r = int(radius) + 1
    for cx, cy in corners:
        xs = range(lo, lo + r) if cx < size / 2 else range(hi - r, hi)
        ys = range(lo, lo + r) if cy < size / 2 else range(hi - r, hi)
        for y in ys:
            for x in xs:
                inside = 0
                for sy in range(samples):
                    for sx in range(samples):
                        px, py = x + (sx + 0.5) / samples, y + (sy + 0.5) / samples
                        # only the quarter beyond the corner's centre is curved
                        dx = px - cx if (px - cx) * (cx - size / 2) > 0 else 0
                        dy = py - cy if (py - cy) * (cy - size / 2) > 0 else 0
                        inside += dx * dx + dy * dy <= radius * radius
                alpha[y * size + x] = round(255 * inside / (samples * samples))
    return alpha


def rgba(rgb, alpha):
    out = bytearray(len(alpha) * 4)
    out[0::4], out[1::4], out[2::4], out[3::4] = rgb[0::3], rgb[1::3], rgb[2::3], alpha
    return out


def halve(buf, size):
    """Shrink RGBA bytes by half, averaging each 2 x 2 block with its alpha as weight."""
    half = size // 2
    out = bytearray(half * half * 4)
    for y in range(half):
        for x in range(half):
            px = [((2 * y + dy) * size + 2 * x + dx) * 4 for dy in (0, 1) for dx in (0, 1)]
            a = sum(buf[p + 3] for p in px)
            o = (y * half + x) * 4
            if a:
                for c in range(3):
                    out[o + c] = round(sum(buf[p + c] * buf[p + 3] for p in px) / a)
            out[o + 3] = round(a / 4)
    return out


def png(path, buf, size, channels):
    """Write bytes as an 8-bit PNG: RGB (channels 3) or RGBA (channels 4)."""
    stride = size * channels
    raw = b"".join(b"\x00" + bytes(buf[y * stride:(y + 1) * stride]) for y in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", size, size, 8, 2 if channels == 3 else 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def catalog(folder):
    """Create folder/Assets.xcassets with an empty AppIcon set and return the set's folder."""
    assets = folder / "Assets.xcassets"
    icon = assets / "AppIcon.appiconset"
    icon.mkdir(parents=True, exist_ok=True)
    write_json(assets / "Contents.json", {"info": {"author": "xcode", "version": 1}})
    return icon


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=APPLE, help="folder holding iOS/App, Watch/App and Mac (default: apps/apple)")
    out = parser.parse_args(argv).out

    for folder, platform, zoom in ((out / "iOS" / "App", "ios", 1.0), (out / "Watch" / "App", "watchos", WATCH_ZOOM)):
        icon = catalog(folder)
        png(icon / "AppIcon.png", art(1024, zoom=zoom), 1024, 3)
        write_json(icon / "Contents.json", {"images": [{"filename": "AppIcon.png", "idiom": "universal", "platform": platform,
                                                        "size": "1024x1024"}], "info": {"author": "xcode", "version": 1}})

    icon = catalog(out / "Mac")
    size, buf = 1024, rgba(art(1024, inset=MAC_INSET), rounded_alpha(1024, MAC_INSET, MAC_RADIUS))
    pixels = {size: buf}
    while size > min(MAC_SIZES):
        buf, size = halve(buf, size), size // 2
        pixels[size] = buf
    images = []
    for points in MAC_SIZES:
        for scale in (1, 2):
            name = "icon_%dx%d%s.png" % (points, points, "-2x" if scale == 2 else "")  # no "@": it reads as an address
            png(icon / name, pixels[points * scale], points * scale, 4)
            images.append({"filename": name, "idiom": "mac", "scale": "%dx" % scale, "size": "%dx%d" % (points, points)})
    write_json(icon / "Contents.json", {"images": images, "info": {"author": "xcode", "version": 1}})
    print("wrote the app icons under", out)


if __name__ == "__main__":
    main()
