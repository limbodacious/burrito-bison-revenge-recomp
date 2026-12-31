"""Add to winport/pictures.txt: which shapes the build paints ahead for the game's first start, and how large.
usage: python -I tools/paint_list.py [--new] [--start=<sprites-start.bin>] <sprites file>...   (the best first: its order is kept)
A long play leaves its painted pictures in save/sprites.bin. Only the numbers of each are taken, never a pixel:
the build paints them again from the player's own game (spr_bake in tools/patch_sprites.py reads the list).
What the list has already stays, in its order; --new starts an empty one. --start: the start pictures that play began
with. They came from this list, in whole tiles at each size: taken as played they would make its areas grow every time."""
import pathlib, struct, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "winport/pictures.txt"
REC = struct.Struct("<IIQQQ8d12i4I")
TILE, TILE_PART = 504, 1000000
MEMBER = struct.Struct("<QQ8d")   # a shape of a set: where, corners, affine, scale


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


def numbers(v): return " ".join(f"{x:.17g}" for x in v)


def alike(m, n):
    """The same turn and size, within 1%."""
    size = max(abs(n[i]) for i in (0, 1, 3, 4))
    return all(abs(m[i] - n[i]) < 0.01 * size for i in (0, 1, 3, 4))


def place(n):
    """Where on the pixel, in quarters."""
    return tuple(round(4 * n[i]) & 3 for i in (2, 5))


class List:
    def __init__(self): self.links, self.lines, self.have, self.tiles, self.sets = {}, [], {}, {}, {}

    def shape(self, a, b, part, n, area=(), phase=None):
        """phase: where on the pixel it stood, if it was painted at the list's own height. That is a picture of its own."""
        same = self.have.setdefault((a, b, part, bool(area)), [])
        if any(alike(m, n) and (phase is None or p is None or phase == p) for m, p in same): return
        same.append((n, phase))
        self.lines.append(f"{'C' if area else 'S'} {a} {b} {part} {numbers(n)}" + "".join(f" {v:.9g}" for v in area))

    def tile(self, a, b, n, box):
        for g in self.tiles.setdefault((a, b), []):
            if abs(g[0][0] / n[0] - 1) < 0.01:
                g[1] = [*map(min, g[1][:2], box[:2]), *map(max, g[1][2:], box[2:])]
                return
        self.tiles[a, b].append([n, box])

    def group(self, a, b, members):
        same = self.sets.setdefault((a, b), [])
        if not any(alike(m[0][2], members[0][2]) for m in same): same.append(members)

    def read(self, text):
        for line in text.splitlines()[1:]:
            kind, *f = line.split()
            if kind == "K": self.links.update(dict.fromkeys(int(v, 16) for v in f))
            elif kind == "G":
                m = f[3:]
                self.group(int(f[0]), int(f[1]), [(int(m[i]), int(m[i + 1]), [float(v) for v in m[i + 2:i + 10]]) for i in range(0, len(m), 10)])
            else:
                a, b, part, v = int(f[0]), int(f[1]), int(f[2]), [float(x) for x in f[3:]]
                if kind == "T": self.tile(a, b, v[:8], v[8:])
                else:   # every line stays, also those that differ only by where on the pixel they stand
                    self.have.setdefault((a, b, part, kind == "C"), []).append((v[:8], place(v)))
                    self.lines.append(line)

    def add(self, r, packed):
        a, b, k, part, x0, y0, phase, cut, w, h, high = r[3], r[4], r[5:13], r[13], r[16], r[17], r[18:20], r[20], r[21], r[22], r[24]
        if r[1] == 2:
            q = words(packed)
            self.links.update(dict.fromkeys(q[i] | q[i + 1] << 32 for i in range(0, len(q), 2)))
            return
        if high <= 0: return
        z = 1080 / high
        if r[1] == 3:
            q = words(packed)
            raw = struct.pack(f"<{len(q)}I", *q)
            if w * 4 == MEMBER.size and len(raw) == MEMBER.size * h:
                self.group(a, b, [(m[0], m[1], [v * z for v in m[2:]]) for m in MEMBER.iter_unpack(raw)])
            return
        if r[1] != 1 or a >= 1 << 32 or b >> 42 or b >> 40 & 1: return   # a set, text or a drawing: only a hash of it is known
        n = [v * z for v in k]
        if part >= TILE_PART:
            y, x = divmod(part - TILE_PART, 1000)
            self.tile(a, b, n, [v * TILE * z for v in (x - 500, y - 500, x - 499, y - 499)])
        else:
            self.shape(a, b, part, n, [v * z for v in (x0 + 2, y0 + 2, x0 + w - 2, y0 + h - 2)] if cut else (), place(n) if high == 1080 else None)

    def text(self, game):
        ids = [f"{v:x}" for v in self.links]
        out = [f"pictures {game:x}", *("K " + " ".join(ids[i:i + 400]) for i in range(0, len(ids), 400)), *self.lines]
        out += [f"T {a} {b} -1 {numbers(n)}" + "".join(f" {v:.9g}" for v in box) for (a, b), g in self.tiles.items() for n, box in g]
        out += [f"G {a} {b} {len(m)} " + " ".join(f"{at} {nv} {numbers(v)}" for at, nv, v in m) for (a, b), g in self.sets.items() for m in g]
        return "\n".join(out) + "\n"


def main():
    args = sys.argv[1:]
    fresh = "--new" in args
    seen = {x[0][1:25] for f in args if f.startswith("--start=") for x in records(pathlib.Path(f[8:]))}
    recs = [x for f in args if not f.startswith("--") for x in records(pathlib.Path(f)) if x[0][1:25] not in seen]
    sums = {r[2] for r, _ in recs}
    if len(sums) != 1: sys.exit("The files are of different game data.")
    game, all_ = sums.pop(), List()
    if OUT.exists() and not fresh:
        old = OUT.read_text(encoding="ascii")
        if old.split(None, 2)[1] != f"{game:x}": sys.exit(f"{OUT.name} is for other game data: --new starts it over.")
        all_.read(old)
    recs.sort(key=lambda x: x[0][24] != 1080)   # those need no rounding; the order inside stays
    for r, packed in recs: all_.add(r, packed)
    OUT.write_text(all_.text(game), encoding="ascii", newline="\n")
    print(f"{OUT.name}: {len(all_.lines)} shapes, {sum(map(len, all_.tiles.values()))} in tiles, {sum(map(len, all_.sets.values()))} sets, "
          f"{len(all_.links)} links, {OUT.stat().st_size >> 10} KB")


if __name__ == "__main__":
    main()
