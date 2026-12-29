"""List the sounds a Flash file starts from its timeline (StartSound tags). starts(bytes) -> [(sprite id, frame, sound id, stop, loops)]
usage: python -I tools/start_sounds.py <file.swf>"""
import zlib, struct, sys
def starts(b):
    if len(b) < 9 or b[:3] not in (b"CWS", b"FWS"): raise ValueError("Expected CWS or FWS")
    if b[:3] == b"CWS":
        dec = zlib.decompressobj()
        d = dec.decompress(b[8:], 64 << 20)
        if not dec.eof: raise ValueError("Truncated or oversized movie")
    else: d = b[8:]
    out = []
    def walk(p, end, clip, depth=0):
        if depth > 128: raise ValueError("Excessive nesting")
        frame = 1
        while p < end:
            h, = struct.unpack_from("<H", d, p); p += 2; t, n = h >> 6, h & 63
            if n == 63: n, = struct.unpack_from("<I", d, p); p += 4
            if p + n > end or (t == 39 and n < 4) or (t == 15 and n < 3): raise ValueError("Invalid tag")
            if t == 0: break
            if t == 1: frame += 1
            elif t == 39: walk(p + 4, p + n, struct.unpack_from("<H", d, p)[0], depth+1)
            elif t == 15:
                sid, f = struct.unpack_from("<HB", d, p); q = p + 3 + 4*(f & 1) + 4*(f >> 1 & 1)
                if q + (2 if f & 4 else 0) > p + n: raise ValueError("Invalid StartSound")
                out.append((clip, frame, sid, f >> 5 & 1, struct.unpack_from("<H", d, q)[0] if f & 4 else 1, f >> 4 & 1, f & 11))
            p += n
    walk((5 + 4*(d[0] >> 3) + 7)//8 + 4, len(d), 0)
    return out
if __name__ == "__main__":
    for r in starts(open(sys.argv[1], "rb").read(64 << 20)): print("clip %d frame %d sound %d stop %d loops %d nomultiple %d other-flags %d" % r)
