"""Is any art or sound of the game left in the download? Looks in every file of the release for pieces of the game's own
files and of what FirstStart.exe makes from them. Needs numpy and the original bbr_k.swf, no build folders. Never opens the game.
usage: python -I tools/check_release.py [folder, default build/win/release]"""
import pathlib, shutil, struct, subprocess, sys, tempfile, zlib
import numpy as np
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from from_swf import movies
APP = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build/win/release"
SWF = ROOT / "content/kongregate.com/BurritoBisonRevenge/bbr_k.swf"
CODE = {72, 82, 76, 43, 41, 64, 77, 9, 65, 69, 0, 1, 86}   # the game's scripts, names of things, and settings
WORDS = (", tag 37", ", tag 39")   # text boxes, and the names of things inside clips: words the scripts need, shown but no fault
FEW = 40   # letter widths, text positions and chance: this many pieces of a table are 640 bytes, no picture or sound
STEP, EVERY = 16, 64   # a piece of 16 bytes, one in each 64: a picture or sound of 80 bytes can't slip through whole


def tags(swf):
    """(kind, bytes) of every tag"""
    if swf[:1] == b"C": swf = swf[:8] + zlib.decompressobj().decompress(swf[8:])
    at = 8 + ((swf[8] >> 3) * 4 + 5 + 7) // 8 + 4
    while at < len(swf):
        head = struct.unpack_from("<H", swf, at)[0]
        at += 2
        n = head & 63
        if n == 63: n = struct.unpack_from("<I", swf, at)[0]; at += 4
        yield head >> 6, swf[at:at + n]
        at += n


def sources():
    for name, file in movies(SWF, None).items():
        kinds = {}
        for kind, data in tags(file):
            if kind == 39: data = data[4:]
            if kind not in CODE: kinds.setdefault(kind, []).append(data)
            if kind in (20, 36):   # a picture as zlib data: its dots too
                try: kinds.setdefault(f"{kind} unpacked", []).append(zlib.decompressobj().decompress(data[8 if data[2] == 3 else 7:]))
                except zlib.error: pass
        for kind, parts in kinds.items(): yield f"{name}, tag {kind}", b"".join(parts)
    with tempfile.TemporaryDirectory(dir=ROOT / "build/win", prefix="check-release-") as tmp:
        for f in (APP / "FirstStart.exe", SWF): shutil.copyfile(f, pathlib.Path(tmp) / f.name)   # without the game beside it, it paints nothing
        subprocess.run([str(pathlib.Path(tmp) / "FirstStart.exe"), "--quiet"], check=True, timeout=900)
        for f in sorted((pathlib.Path(tmp) / "game-data").glob("*.z6")):
            name, columns, _ = f.name.split(".")
            d = np.frombuffer(zlib.decompress(f.read_bytes()), np.uint8)
            yield f"table {name}", (d if columns == "1" else d.reshape(int(columns), -1).T).tobytes()


def counting(b):
    """character codes in order, as in every font and in Windows' own tables"""
    for o in (0, 1):
        u = struct.unpack_from("<7H", b, o)
        if all(0 < y - x <= 12 for x, y in zip(u, u[1:])) and u[-1] < 0x3000: return True
    return False


def words(data, offset):
    n = (len(data) - offset) // 8
    return np.frombuffer(data, "<u8", n, offset)


def pieces(data):
    """each 16-byte piece as one number, without the dull ones (few different bytes)"""
    w = np.frombuffer(data[:len(data) // EVERY * EVERY], np.uint8).reshape(-1, EVERY)[:, :STEP]
    s = np.sort(w, axis=1)
    w = w[(np.diff(s, axis=1) != 0).sum(1) >= 7]
    two = np.ascontiguousarray(w).view("<u8").reshape(-1, 2)
    return mix(two[:, 0], two[:, 1])


def mix(a, b): return a * np.uint64(0x9E3779B97F4A7C15) ^ b * np.uint64(0xC2B2AE3D27D4EB4F)


def has(data, want):
    """where a wanted piece starts in data"""
    found = []
    for o in range(8):
        w = words(data, o)
        m = mix(w[:-1], w[1:])
        at = np.searchsorted(want, m)
        at[at == len(want)] = 0
        found.append(np.nonzero(want[at] == m)[0] * 8 + o)
    return np.sort(np.concatenate(found))


if __name__ == "__main__":
    bad = 0
    files = [f for f in sorted(APP.rglob("*")) if f.is_file()]
    print("files:", ", ".join(f"{f.relative_to(APP).as_posix()} {f.stat().st_size / 1e6:.1f} MB" for f in files))
    strange = [f.name for f in files if "game-data" in f.parts or "save" in f.parts or f.suffix in (".swf", ".bin", ".z6", ".sol")]
    bad += bool(strange); print("PASS no game files" if not strange else f"ERROR game files: {strange}")
    held = {f: f.read_bytes() for f in files}
    whole = []
    for name, data in sources():
        want = np.unique(pieces(data))
        if not len(want): print(f"     {name}: nothing to look for in {len(data)} bytes"); continue
        if len(whole) < 1 and len(data) > 1000: whole = [data]
        for f, d in held.items():
            if len(d) < 32: continue
            hits = [int(h) for h in has(d, want) if not counting(d[h:h + 16])]
            if not hits: continue
            fine = name.endswith(WORDS) or len(hits) < FEW and name.startswith("table")
            bad += not fine
            print(f"{'ok   ' if fine else 'ERROR'} {f.name} holds {len(hits)} pieces of {name} ({len(want)} looked for):", ", ".join(f"{h:#x} {d[h:h + 16].hex()}" for h in hits[:4]))
        else: print(f"     {name}: {len(want)} pieces looked for")
    planted = held[max(held, key=lambda f: f.stat().st_size)][:5_000_003] + whole[0][:2000]   # the check itself must notice
    bad += (seen := not len(has(planted, np.unique(pieces(whole[0]))))); print("PASS a planted piece is noticed" if not seen else "ERROR a planted piece goes unnoticed")
    print("PASS no art or sound found" if not bad else f"{bad} ERRORS")
    sys.exit(bad > 0)
