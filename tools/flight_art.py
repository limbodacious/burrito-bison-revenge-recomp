"""Bake the private flight sheet. build_flight.py supplies a new, empty output path.
The original timeline holds the same drawing for several ticks. Keep those holds
as references to the same atlas rectangle, not as copies of its pixels.
"""
import hashlib
import math
import re
from pathlib import Path
import struct
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from swf_art import Movie, tags, draw


def poses(movie, clip, first, last, exclude):
    """Extract a single drawing layer. Refuse unexpected active layers or effects."""
    depths = {}
    frame = 1
    for tag, p, size in tags(movie.d, *movie.sprites[clip]):
        if tag == 26:
            flags, depth = struct.unpack_from("<BH", movie.d, p)
            if flags & 2:
                shape = struct.unpack_from("<H", movie.d, p + 3)[0]
                depths[depth] = shape
            if depths.get(depth) not in exclude and flags & 0xd8:
                raise ValueError(f"unsupported placement {clip}/{frame} flags {flags}")
        elif tag == 28:
            depths.pop(struct.unpack_from("<H", movie.d, p)[0], None)
        elif tag == 1:
            if first <= frame:
                visible = [shape for shape in depths.values() if shape not in exclude]
                if len(visible) != 1 or visible[0] not in movie.shapes:
                    raise ValueError(f"unexpected layers {clip}/{frame} {visible}")
                yield visible[0]
            if frame == last:
                return
            frame += 1
        elif tag != 43:
            raise ValueError(f"unhandled tag {tag} in {clip}/{frame}")
    raise ValueError(f"short timeline {clip}")


def paint(movie, symbol, width, flip=False):
    art = movie.art(symbol)
    extent = [(x, y) for rgba, edges in art if rgba[3] for x, y, _, _ in edges]
    xs, ys = zip(*extent)
    ratio = (max(ys) - min(ys)) / (max(xs) - min(xs))
    side = math.ceil(width * max(1, ratio))
    pixels = draw(art, side, fine=2 if side < 800 else 1)
    picture = Image.frombytes("RGBA", (side, side), bytes(pixels))
    bounds = picture.getbbox()
    if not bounds:
        raise ValueError(f"empty drawing {symbol}")
    picture = picture.crop(bounds)
    return ImageOps.mirror(picture) if flip else picture


def lettering(text, size):
    font = ImageFont.load_default(size=size)
    left, top, right, bottom = font.getbbox(text)
    tile = Image.new("RGBA", (right - left + 12, bottom - top + 12))
    brush = ImageDraw.Draw(tile)
    for offset, color, stroke in [(2, "#451733", 4), (0, "#fff078", 3)]:
        brush.text((6 - left, 5 - top + offset), text, font=font, fill=color,
                   stroke_width=stroke, stroke_fill="#521530")
    return tile


def export(folder):
    raw = (ROOT / "game.swf").read_bytes()
    movie = Movie(raw)
    pictures = {}
    index = {}

    def picture(name, frame, symbol, width, flip=False):
        key = symbol, width, flip
        if key not in pictures:
            pictures[key] = paint(movie, symbol, width, flip)
        index[name, frame] = key

    for name, clip, start, stop, skip, width in [
        ("run", 1106, 1, 22, {662}, 110),
        ("ready", 438, 1, 5, {74}, 248),
        ("launch", 438, 7, 14, {74}, 228),
        ("puff", 604, 1, 10, {74}, 240),
    ]:
        for frame, symbol in enumerate(poses(movie, clip, start, stop, skip)):
            picture(name, frame, symbol, width, name != "puff")

    for name, symbols, width, mirror in [
        ("pose", [82, 89, 101, 117, 134, 139], 236, True),
        ("hurt", [142, 143, 144], 218, True),
        ("dive", [230, 231], 254, True),
        ("flame", [225, 226], 152, False),
        ("land", [298], 272, True),
        ("burst", [674, 676, 677, 678, 679, 680, 681, 682], 188, False),
        ("clouds", [858], 1920, False),
        ("city", [838], 1780, False),
        ("stands", [846], 1780, False),
        ("hills", [839], 1800, False),
        ("desert", [847], 1720, False),
        ("ground", [861, 862], 1550, False),
        ("ring", [986], 1200, False),
        ("cookie", [879], 312, False),
        ("meter", [1794], 324, False),
        ("target", [1795], 280, False),
        ("needle", [1808], 34, False),
        ("hub", [1810], 76, False),
        ("rocket", [1440], 96, False),
        ("coin", [1203], 68, False),
        ("plate", [1894], 320, False),
    ]:
        for frame, symbol in enumerate(symbols):
            picture(name, frame, symbol, width, mirror)

    for name, words, size in [
        ("digit", "0123456789", 44), ("metre", ["M"], 42),
        ("start", ["CLICK OR SPACE TO LAUNCH"], 40),
        ("stomp", ["CLICK OR SPACE TO STOMP"], 32),
        ("retry", ["CLICK OR SPACE TO RETRY"], 40),
        ("perfect", ["PERFECT!"], 62),
    ]:
        for frame, word in enumerate(words):
            pictures[word] = lettering(word, size)
            index[name, frame] = word

    catalog = (ROOT / "data/pictures.def").read_text(encoding="ascii")
    expected = {(name, frame)
                for name, count in re.findall(r"PICTURE\((\w+), (\d+)\)", catalog)
                for frame in range(int(count))}
    if index.keys() != expected:
        raise ValueError(f"flight picture mismatch: {sorted(expected ^ index.keys())}")

    # One transparent texel around every tile keeps bilinear sampling local.
    positions = {}
    x = y = 2
    row = 0
    for key, tile in sorted(pictures.items(), key=lambda pair: -pair[1].height):
        if x + tile.width + 2 > 4096:
            x = 2
            y += row + 4
            row = 0
        positions[key] = x, y, tile.width, tile.height
        row = max(row, tile.height)
        x += tile.width + 4
    if y + row + 2 > 4096:
        raise ValueError("flight sheet exceeds 4096 pixels")
    sheet = Image.new("RGBA", (4096, y + row + 2))
    for key, tile in pictures.items():
        sheet.paste(tile, positions[key][:2])
    with (folder / "atlas.bmp").open("xb") as output:
        sheet.save(output, format="BMP")
    art_id = hashlib.sha256((folder / "atlas.bmp").read_bytes()).hexdigest()[:16]
    with (folder / "atlas.txt").open("x", encoding="ascii") as output:
        print("BBR1", art_id, file=output)
        for (name, frame), key in index.items():
            print(name, frame, *positions[key], file=output)


if __name__ == "__main__":
    export(Path(sys.argv[1]))
