"""Paint sprites-start.bin with the finished game: the pictures it would otherwise paint while you play.
usage: python -I tools/paint_start.py [size like 1920x1080]...   (none: this PC's screens and the game's first window)
The game runs unseen and silent, paints what winport/pictures.txt lists from the player's own game data, and closes.
build_win.py does this at the end of a build. Without the file the game works, but is slower the first time."""
import ctypes, os, pathlib, shutil, subprocess, sys, time
ROOT = pathlib.Path(__file__).resolve().parent.parent
APP, WORK = ROOT / "build/win/app", ROOT / "build/win/paint"
LIST, START = ROOT / "winport/pictures.txt", APP / "sprites-start.bin"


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


def fresh():
    made_of = [LIST, ROOT / "build/game/game.swf", ROOT / "build/win/patched/render_webgpu.c"]
    return START.exists() and all(not f.exists() or f.stat().st_mtime < START.stat().st_mtime for f in made_of)


def make(sizes=None):
    """True when the file is there."""
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BBR_", "SWF_"))}
    # paths from ROOT: the game reads them as plain letters
    env |= {"BBR_REMOTE": "1", "BBR_MUTE": "1", "BBR_WIDE": "1", "BBR_PAINT": "winport/pictures.txt", "BBR_SPRITES_SEED": "0",
            "SWF_SO_STORE_DIR": "build/win/paint"}
    good = 0
    for w, h in sizes or screens():
        t = time.time()
        try:
            r = subprocess.run([str(APP / "BurritoBisonRevenge.exe")], cwd=ROOT, env=env | {"BBR_PAINT_FOR": f"{w}x{h}"},
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=400)
            said = [s for s in r.stderr.splitlines() if s.startswith("paint: ")]
            done = r.returncode == 0 and bool(said)
            print(f"{said[-1] if said else 'paint: the game closed early, code ' + hex(r.returncode & 0xFFFFFFFF)} in {time.time() - t:.0f} s", flush=True)
        except subprocess.TimeoutExpired:
            done = False
            print(f"paint: no answer for {w} x {h}", flush=True)
        good += done
        if not done: break
    made = WORK / "sprites.bin"
    if good and made.exists(): os.replace(made, START)
    shutil.rmtree(WORK, ignore_errors=True)
    if good: print(f"sprites-start.bin: {START.stat().st_size / 1e6:.0f} MB, ready for the first start", flush=True)
    else: print("No start pictures. The game works, but is slower the first time you see each place.", flush=True)
    return good > 0


if __name__ == "__main__":
    sys.exit(not make([tuple(map(int, a.split("x"))) for a in sys.argv[1:]]))
