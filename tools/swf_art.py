"""Draw a shape or the first picture of a sprite from a SWF, with nothing but Python. Used for the program's icon."""
import struct, zlib


class Bits:
    def __init__(s, d, p): s.d, s.p = d, p * 8
    def u(s, n):
        if not n: return 0
        a, b = s.p >> 3, (s.p + n + 7) >> 3
        v = int.from_bytes(s.d[a:b], "big") >> (b * 8 - s.p - n) & (1 << n) - 1
        s.p += n
        return v
    def i(s, n):
        v = s.u(n)
        return v - (1 << n) if n and v >> (n - 1) else v
    def align(s): s.p = (s.p + 7) & ~7
    def byte(s): s.align(); return s.u(8)
    def word(s): return s.byte() | s.byte() << 8
    def matrix(s):
        s.align(); a = d = 1.0; b = c = 0.0
        if s.u(1): n = s.u(5); a, d = s.i(n) / 65536, s.i(n) / 65536
        if s.u(1): n = s.u(5); b, c = s.i(n) / 65536, s.i(n) / 65536
        n = s.u(5); x, y = s.i(n), s.i(n); s.align()
        return a, b, c, d, x, y


def tags(d, p, end):
    while p < end:
        h, = struct.unpack_from("<H", d, p); p += 2; n = h & 63
        if n == 63: n, = struct.unpack_from("<I", d, p); p += 4
        yield h >> 6, p, n
        p += n


class Movie:
    def __init__(s, raw):
        s.d = d = raw[:8] + zlib.decompress(raw[8:]) if raw[:3] == b"CWS" else raw
        s.shapes, s.sprites = {}, {}
        for t, p, n in tags(d, 8 + (5 + 4 * (d[8] >> 3) + 7) // 8 + 4, len(d)):
            if t in (2, 22, 32, 83): s.shapes[struct.unpack_from("<H", d, p)[0]] = (t, p + 2)
            elif t == 39: s.sprites[struct.unpack_from("<H", d, p)[0]] = (p + 4, p + n)

    def shape(s, key):
        """[(colour, [straight edges])] from back to front, in twips."""
        t, p = s.shapes[key]; b = Bits(s.d, p)
        for _ in range(2 if t == 83 else 1):
            b.align(); n = b.u(5); [b.i(n) for _ in range(4)]; b.align()
        if t == 83: b.byte()
        colour = lambda: tuple(b.byte() for _ in range(3)) + (b.byte() if t in (32, 83) else 255,)
        def count(): n = b.byte(); return b.word() if n == 255 and t > 2 else n
        def fill():
            k = b.byte()
            if k == 0: return colour()
            b.matrix()
            if k in (0x10, 0x12, 0x13):
                stops = [(b.byte(), colour()) for _ in range(b.byte() & 15)]
                if k == 0x13: b.word()
                return min(stops, key=lambda x: abs(x[0] - 128))[1]   # the middle colour is close enough at icon size
            b.word(); return (0, 0, 0, 0)
        def styles():
            f = [fill() for _ in range(count())]; l = []
            for _ in range(count()):
                w = b.word()
                if t != 83: l.append((w, colour())); continue
                b.align(); cap = b.u(2); join = b.u(2); has = b.u(1); b.u(11)
                if join == 2: b.word()
                l.append((w, fill() if has else colour()))
            b.align(); return f, l, b.u(4), b.u(4)
        F, L, nf, nl = styles(); out, polys, strokes = [], {}, []
        x = y = f0 = f1 = ln = 0
        def flush():
            out.extend((F[i - 1], e) for i, e in sorted(polys.items())); out.extend(strokes); polys.clear(); strokes.clear()
        def edge(x0, y0, x1, y1):
            if f0 != f1:
                for f in (f0, f1):
                    if f: polys.setdefault(f, []).append((x0, y0, x1, y1))
            if ln and (x0, y0) != (x1, y1):
                w, c = L[ln - 1]; w = max(w, 20) / 2; h = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** .5; u, v = (x1 - x0) / h * w, (y1 - y0) / h * w
                q = [(x0 - v - u / 3, y0 + u - v / 3), (x1 - v + u / 3, y1 + u + v / 3), (x1 + v + u / 3, y1 - u + v / 3), (x0 + v - u / 3, y0 - u - v / 3)]
                strokes.append((c, [(*q[i], *q[i - 3]) for i in range(4)]))
        while True:
            if b.u(1):
                if b.u(1):
                    n = b.u(4) + 2
                    if b.u(1): dx, dy = b.i(n), b.i(n)
                    elif b.u(1): dx, dy = 0, b.i(n)
                    else: dx, dy = b.i(n), 0
                    edge(x, y, x + dx, y + dy); x += dx; y += dy
                else:
                    n = b.u(4) + 2; cx, cy, ax, ay = x + b.i(n), y + b.i(n), 0, 0
                    ax, ay = cx + b.i(n), cy + b.i(n); px, py = x, y
                    for k in range(1, 9):
                        q = k / 8; r = 1 - q; nx, ny = r * r * x + 2 * r * q * cx + q * q * ax, r * r * y + 2 * r * q * cy + q * q * ay
                        edge(px, py, nx, ny); px, py = nx, ny
                    x, y = ax, ay
            else:
                fl = b.u(5)
                if not fl: break
                if fl & 1: n = b.u(5); x, y = b.i(n), b.i(n)
                if fl & 2: f0 = b.u(nf)
                if fl & 4: f1 = b.u(nf)
                if fl & 8: ln = b.u(nl)
                if fl & 16: flush(); F, L, nf, nl = styles()
        flush(); return out

    def first_frame(s, key):
        """[(depth, id, matrix)] of a sprite's first picture."""
        r = {}
        for t, p, n in tags(s.d, *s.sprites[key]):
            if t == 1: break
            if t not in (26, 70): continue
            fl = s.d[p]; q = p + (1 if t == 26 else 2); hi = 0 if t == 26 else s.d[p + 1]
            depth, = struct.unpack_from("<H", s.d, q); q += 2
            if hi & 8: q = s.d.index(b"\0", q) + 1
            if not fl & 2: continue
            i, = struct.unpack_from("<H", s.d, q)
            r[depth] = (depth, i, Bits(s.d, q + 2).matrix() if fl & 4 else (1, 0, 0, 1, 0, 0))
        return [r[k] for k in sorted(r)]

    def art(s, key, m=(1, 0, 0, 1, 0, 0), depth=0):
        if key in s.shapes:
            f = lambda x, y: (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])
            return [(c, [(*f(a, b), *f(x, y)) for a, b, x, y in e]) for c, e in s.shape(key)]
        if key not in s.sprites or depth > 8: return []
        out = []
        for _, i, k in s.first_frame(key):
            out += s.art(i, (m[0] * k[0] + m[2] * k[1], m[1] * k[0] + m[3] * k[1], m[0] * k[2] + m[2] * k[3], m[1] * k[2] + m[3] * k[3],
                             m[0] * k[4] + m[2] * k[5] + m[4], m[1] * k[4] + m[3] * k[5] + m[5]), depth + 1)
        return out


def draw(art, size, fine=4, view=None):
    """view: (left, top, side) as parts of the whole picture's longer side. Square see-through picture as RGBA bytes; each dot is the average of fine x fine smaller ones."""
    pts = [(e[i], e[i + 1]) for c, es in art if c[3] for e in es for i in (0, 2)]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts); y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    n = size * fine; k = n / max(x1 - x0, y1 - y0); ox = (n - (x1 - x0) * k) / 2 - x0 * k; oy = (n - (y1 - y0) * k) / 2 - y0 * k
    if view: k /= view[2]; ox = (ox - view[0] * n) / view[2]; oy = (oy - view[1] * n) / view[2]
    rows = [bytearray(n * 4) for _ in range(n)]
    for c, es in art:
        if not c[3]: continue
        hits = {}
        for a, b, x, y in es:
            a, b, x, y = a * k + ox, b * k + oy, x * k + ox, y * k + oy
            if b > y: a, b, x, y = x, y, a, b
            for r in range(max(0, int(b + .5)), min(n, int(y + .5))):
                hits.setdefault(r, []).append(a + (r + .5 - b) * (x - a) / (y - b))
        al = c[3] / 255
        for r, xs in hits.items():
            xs.sort(); row = rows[r]
            for l, h in zip(xs[::2], xs[1::2]):
                l, h = max(0, int(l + .5)), min(n, int(h + .5))
                if l >= h: continue
                if c[3] == 255: row[l * 4:h * 4] = bytes(c) * (h - l); continue
                for q in range(l * 4, h * 4, 4):
                    ba = row[q + 3] / 255; oa = al + ba * (1 - al)
                    for z in range(3): row[q + z] = int((c[z] * al + row[q + z] * ba * (1 - al)) / oa)
                    row[q + 3] = int(oa * 255 + .5)
    out = bytearray()
    for y in range(size):
        g = rows[y * fine:(y + 1) * fine]
        for x in range(size):
            px = [r[q:q + 4] for r in g for q in range(x * fine * 4, (x + 1) * fine * 4, 4)]; a = sum(p[3] for p in px)
            out += bytes([sum(p[z] * p[3] for p in px) // a for z in range(3)] + [a // len(px)]) if a else b"\0\0\0\0"
    return bytes(out)
