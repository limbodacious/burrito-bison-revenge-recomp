"""Find missing one-pixel rows: a run of pixels unlike both the row above and the row below, which match each other.
usage: python -I tools/bars.py <picture or folder> ...     one line per picture, exit 1 if any has bars
A row counts when such a run is at least RUN pixels wide; a picture has bars when ROWS rows count."""
import sys, pathlib
import numpy as np
from PIL import Image
RUN, ROWS, OFF, SAME = 40, 3, 24, 14
def rows(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16); up, me, dn = a[:-2], a[1:-1], a[2:]
    hit = (np.abs(me-up).max(2) > OFF) & (np.abs(me-dn).max(2) > OFF) & (np.abs(up-dn).max(2) < SAME)
    out = []
    for y in np.flatnonzero(hit.sum(1) >= RUN):
        e = np.flatnonzero(np.diff(np.concatenate(([0], hit[y].view(np.int8), [0])))); s, n = e[::2], e[1::2]-e[::2]; i = n.argmax()
        if n[i] >= RUN: out.append((int(y)+1, int(s[i]), int(n[i])))
    return out
if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    bad = 0
    for p in map(pathlib.Path, sys.argv[1:]):
        for f in sorted(p.rglob("*.png")) if p.is_dir() else [p]:
            r = rows(f); b = len(r) >= ROWS; bad += b
            if b or not p.is_dir(): print("ERROR bars:" if b else "PASS bars:", f, len(r), "rows", r[:8])
    print("pictures with bars:", bad); sys.exit(1 if bad else 0)
