"""Paint sprites-start.bin with the finished game: the pictures it would otherwise paint while you play.
usage: python -I tools/paint_start.py [size like 1920x1080]...   (none: this PC's screens and the game's first window)
The game runs unseen and silent, paints what winport/pictures.txt lists from the player's own game data, and closes.
Only for tests on this PC: a player's own PC paints them on the first start (winport/convert/first_start.cpp). When a size misses
a picture, an older file stays as it was."""
import ctypes, hashlib, os, pathlib, re, shutil, subprocess, sys, time
ROOT = pathlib.Path(__file__).resolve().parent.parent
APP, WORK = ROOT / "build/win/app", ROOT / "build/win/paint"
LIST, START = ROOT / "winport/pictures.txt", APP / "sprites-start.bin"
RECORD = ROOT / "build/win/start-pictures.txt"   # the finished file's sha256, then the sizes painted in it


def screens():
    """The picture's size in the first window and on each screen, 16:9."""
    u, found = ctypes.windll.user32, [(853, 480)]
    u.SetProcessDPIAware()
    rect = ctypes.c_long * 4
    see = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(rect), ctypes.c_void_p)

    def one(_m, _d, r, _p):
        w, h = r.contents[2] - r.contents[0], r.contents[3] - r.contents[1]
        if (w, h) not in found and w >= 480 and h >= 320: found.append((w, h))
        return 1
    found.append((u.GetSystemMetrics(0), u.GetSystemMetrics(1)))   # the main screen first
    u.EnumDisplayMonitors(None, None, see(one), None)
    return found[:4]


def mark():
    with open(START, "rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()


def fresh():
    """True when the file is newer than what it is made of, whole, and holds every size this PC needs."""
    made_of = [LIST, ROOT / "build/game/game.swf", ROOT / "build/win/patched/render_webgpu.c"]
    if not START.exists() or not RECORD.exists(): return False
    if any(f.exists() and f.stat().st_mtime >= START.stat().st_mtime for f in made_of): return False
    said = RECORD.read_text(errors="replace").split()
    return said[:1] == [mark()] and {f"{w}x{h}" for w, h in screens()} <= set(said[1:])


def paint(w, h, env):
    """Adds the pictures for one size to the file in WORK. What went wrong, or ""."""
    made, t = WORK / "sprites.bin", time.time()
    before = made.stat().st_size if made.exists() else 0
    try:
        r = subprocess.run([str(APP / "BurritoBisonRevenge.exe")], cwd=ROOT, env=env | {"BBR_PAINT_FOR": f"{w}x{h}"},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=400)
    except subprocess.TimeoutExpired: return "no answer from the game in 400 s"
    except OSError as e: return f"the game could not be started: {e}"
    said = ([s for s in r.stderr.splitlines() if s.startswith("paint: ")] or [""])[-1]
    count = re.match(r"paint: (\d+) of (\d+) for ", said)
    print(f"{said or 'paint: no word from the game'} in {time.time() - t:.0f} s", flush=True)
    if r.returncode or not count: return f"the game closed early, code {r.returncode & 0xFFFFFFFF:#x}. {said}".strip()
    if count[1] != count[2] or count[2] == "0": return f"pictures are missing: {said[7:]}"
    size = made.stat().st_size if made.exists() else 0
    if size <= before: return f"the game said it was done, but the picture file did not grow ({before} to {size} bytes)"
    return ""


def make(sizes=None):
    """True when every picture of every size is in the file. Otherwise it says which size failed and why."""
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BBR_", "SWF_"))}
    # paths from ROOT: the game reads them as plain letters
    env |= {"BBR_REMOTE": "1", "BBR_MUTE": "1", "BBR_WIDE": "1", "BBR_PAINT": "winport/pictures.txt", "BBR_SPRITES_SEED": "0",
            "SWF_SO_STORE_DIR": "build/win/paint"}
    sizes, why = sizes or screens(), ""
    for i, (w, h) in enumerate(sizes):
        why = paint(w, h, env)
        if why: break
    if not why:
        try:
            os.replace(WORK / "sprites.bin", START)
            RECORD.write_text(" ".join([mark()] + [f"{a}x{b}" for a, b in sizes]) + "\n")
        except OSError as e: why = f"the finished file could not be put beside the game: {e}"
    shutil.rmtree(WORK, ignore_errors=True)
    if not why:
        print(f"sprites-start.bin: {START.stat().st_size / 2**20:.0f} MB, ready for the first start", flush=True)
        return True
    rest = ", ".join(f"{a}x{b}" for a, b in sizes[i + 1:])
    print(f"ERROR start pictures for {w}x{h}: {why}" + (f"\nNot tried after that: {rest}" if rest else "")
          + "\nThen build again. The painting alone: python -I tools/paint_start.py " + " ".join(f"{a}x{b}" for a, b in sizes), flush=True)
    return False


if __name__ == "__main__":
    sys.exit(not make([tuple(map(int, a.split("x"))) for a in sys.argv[1:]]))
