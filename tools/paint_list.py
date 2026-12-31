"""Make winport/pictures.txt: which shapes the build paints ahead for the game's first start, and how large.
usage: python -I tools/paint_list.py <sprites file>...   (the best one first: its order is kept)
A long play leaves its painted pictures in save/sprites.bin. Only the numbers of each are taken, never a pixel:
the build paints them again from the player's own game (spr_bake in tools/patch_sprites.py reads the list)."""
import pathlib, struct, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
REC = struct.Struct("<IIQQQ8d12i4I")
TILE, TILE_PART = 504, 1000000


def records(path):
    b, p = path.read_bytes(), 16
    while p + REC.size <= len(b):
        r = REC.unpack_from(b, p)
        if r[0] != 0x52505342 or p + REC.size + r[25] > len(b): break
        yield r, b[p + REC.size:p + REC.size + r[25]]
        p += REC.size + r[25]


def words(packed):
    o, i, out = struct.unpack(f"<{len(packed) // 4}I", packed), 0, []
    while i < len(o):
        n = o[i] & 0x7FFFFFFF
        if o[i] >> 31: out += [o[i + 1]] * n; i += 2
        else: out += o[i + 1:i + 1 + n]; i += 1 + n
    return out


def row(kind, a, b, part, n, area=()):
    return " ".join([kind, str(a), str(b), str(part), *(f"{v:.17g}" for v in n), *(f"{v:.9g}" for v in area)])


def main():
    recs = [x for f in sys.argv[1:] for x in records(pathlib.Path(f))]
    sums = {r[2] for r, _ in recs}
    if len(sums) != 1: sys.exit("The files are of different game data.")
    recs.sort(key=lambda x: x[0][24] != 1080)   # those need no rounding; the order inside stays
    lines, have, tiles, links = [], {}, {}, {}
    for r, packed in recs:
        a, b, k, part, x0, y0, phase, cut, w, h, high = r[3], r[4], r[5:13], r[13], r[16], r[17], r[18:20], r[20], r[21], r[22], r[24]
        if r[1] == 2:
            q = words(packed)
            links.update(dict.fromkeys(q[i] | q[i + 1] << 32 for i in range(0, len(q), 2)))
            continue
        if a >= 1 << 32 or b >> 42 or b >> 40 & 1: continue   # a group, text or a drawing: only a hash of it is known
        z = 1080 / high
        n = [v * z for v in k]
        if part >= TILE_PART:
            y, x = divmod(part - TILE_PART, 1000)
            box = [v * TILE * z for v in (x - 500, y - 500, x - 499, y - 499)]
            for key, g in tiles.items():
                if key[:2] == (a, b) and abs(key[2] / n[0] - 1) < 0.01:
                    g[1] = [min(g[1][0], box[0]), min(g[1][1], box[1]), max(g[1][2], box[2]), max(g[1][3], box[3])]
                    break
            else: tiles[a, b, n[0]] = [n, box]
            continue
        size = max(abs(n[i]) for i in (0, 1, 3, 4))
        same = have.setdefault((a, b, part, cut != 0), [])
        if any(all(abs(m[i] - n[i]) < 0.01 * size for i in (0, 1, 3, 4)) and (high != 1080 or phase == p) for m, p in same): continue
        same.append((n, phase))
        area = [v * z for v in (x0 + 2, y0 + 2, x0 + w - 2, y0 + h - 2)] if cut else ()
        lines.append(row("C" if cut else "S", a, b, part, n, area))
    big = [row("T", a, b, -1, n, box) for (a, b, _), (n, box) in tiles.items()]
    ids = [f"{v:x}" for v in links]
    linked = ["K " + " ".join(ids[i:i + 400]) for i in range(0, len(ids), 400)]
    out = ROOT / "winport/pictures.txt"
    out.write_text("\n".join([f"pictures {sums.pop():x}", *linked, *lines, *big]) + "\n", encoding="ascii", newline="\n")
    print(f"{out.name}: {len(lines)} shapes, {len(big)} in tiles, {len(ids)} links, {out.stat().st_size >> 10} KB")


main()
