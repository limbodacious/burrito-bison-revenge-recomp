"""The program's icon: the hero's head from the shop, drawn from the player's own game file. Nothing but Python.
Writes build/win/icon/bison.ico, which build_win.py puts in the program. usage: python -I tools/make_icon.py"""
import struct, sys, zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from swf_art import Movie, draw

ROOT = Path(__file__).resolve().parent.parent
SHAPE, N = 1783, 960          # the hero's head as the shop shows it, one drawing on nothing
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def head(raw):
    px = draw(Movie(raw).art(SHAPE), N, 1)
    return [px[i:i + 4] for i in range(0, len(px), 4)]


def shrink(dots, size):
    xs = [i % N for i, d in enumerate(dots) if d[3]]; ys = [i // N for i, d in enumerate(dots) if d[3]]
    x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1; s = max(w, h); x0 -= (s - w) // 2; y0 -= (s - h) // 2
    out = bytearray()
    for y in range(size):
        rows = range(y0 + y * s // size, max(y0 + (y + 1) * s // size, y0 + y * s // size + 1))
        for x in range(size):
            a, b = x0 + x * s // size, x0 + (x + 1) * s // size
            p = [dots[r * N + c] for r in rows if 0 <= r < N for c in range(max(a, 0), min(max(b, a + 1), N))]
            k = [d for d in p if d[3]]; n = max(1, (max(b, a + 1) - a) * len(rows))
            out += bytes([sum(d[z] for d in k) // len(k) for z in range(3)] + [255 * len(k) // n]) if k else b"\0\0\0\0"
    return bytes(out)


def png(p, n):
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + \
        c(b"IDAT", zlib.compress(b"".join(b"\0" + p[y * n * 4:(y + 1) * n * 4] for y in range(n)), 9)) + c(b"IEND", b"")


def bmp(p, n):
    rows = b"".join(bytes(v for x in range(n) for v in (p[(y * n + x) * 4 + 2], p[(y * n + x) * 4 + 1], p[(y * n + x) * 4], p[(y * n + x) * 4 + 3])) for y in range(n - 1, -1, -1))
    return struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, len(rows), 0, 0, 0, 0) + rows + bytes((n + 31) // 32 * 4 * n)


def make(game=ROOT / "build/game/game.swf", out=ROOT / "build/win/icon/bison.ico"):
    if out.exists() and out.stat().st_mtime > Path(__file__).stat().st_mtime: return out
    dots = head(Path(game).read_bytes()); pics = []
    for n in SIZES:
        p = shrink(dots, n); pics.append(png(p, n) if n == 256 else bmp(p, n))
    at = 6 + 16 * len(SIZES); table = struct.pack("<HHH", 0, 1, len(SIZES))
    for n, d in zip(SIZES, pics): table += struct.pack("<BBBBHHII", n & 255, n & 255, 0, 0, 1, 32, len(d), at); at += len(d)
    out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(table + b"".join(pics))
    return out


if __name__ == "__main__": print(make())
