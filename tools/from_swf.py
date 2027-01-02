"""Build the Windows port from the original Kongregate wrapper. No game downloads."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True   # --check is read-only, even in a clean checkout
sys.path.insert(0, str(TOOLS))
import get_wintools as deps

ROOT = TOOLS.parent
BUILD = ROOT / "build"
GAME = BUILD / "game"
MOVIES = BUILD / "movies"
TABLES = BUILD / "tables-orig"
HASH = {
    "intro": "304c54d8f17a907e9aa74f54f8eeb2cdeb7eae6e689ff3dbe336fee53c1a8354",
    "game": "b230d0257d977f4ebd4fb66f0562ddc5223a338c74bb2189b1a136df87475b6e",
    "sounds": "a4ee85c015e5584ffb2e81dedcb5b6fd8701c686fc447f8a936772e83d2bc430",
}


def verify(raw, name):
    if hashlib.sha256(raw).hexdigest() != HASH[name]:
        source = "Kongregate bbr_k.swf" if name == "intro" else name + " SWF"
        raise ValueError(f"Unsupported input. Expected {source} with SHA-256 {HASH[name]}.")
    return raw


def read_swf(path):
    with path.open("rb") as f:
        return f.read(8590579 + 1)


def image(raw):
    # Only called after the compressed bytes match a known hash.
    return b"FWS" + raw[3:8] + zlib.decompress(raw[8:])


def embedded(raw, tag, name):
    d = image(raw)
    p = 8 + (5 + 4 * (d[8] >> 3) + 7) // 8 + 4
    while p < len(d):
        h, = struct.unpack_from("<H", d, p)
        p += 2
        n = h & 63
        if n == 63:
            n, = struct.unpack_from("<I", d, p)
            p += 4
        if h >> 6 == 87 and struct.unpack_from("<H", d, p)[0] == tag:
            return verify(d[p + 6:p + n], name)
        p += n
    raise ValueError(f"Missing embedded {name} movie")


def movies(path, wrapper):
    raw = read_swf(path)
    if hashlib.sha256(raw).hexdigest() == HASH["game"]:
        if wrapper is None:
            wrapper = path.with_name("bbr_k.swf")
            if not wrapper.is_file():
                wrapper = ROOT / "content/kongregate.com/BurritoBisonRevenge/bbr_k.swf"
        if not wrapper.is_file():
            raise ValueError("This is the supported inner game but it lacks the intro. "
                             "Supply the original Kongregate bbr_k.swf directly or with --wrapper.")
        raw = read_swf(wrapper)
    intro = verify(raw, "intro")
    game = embedded(intro, 46, "game")
    return {"game": game, "intro": intro, "sounds": embedded(game, 1942, "sounds")}


def convert(src, dest, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("NODE_")}
    subprocess.run([deps.NODE, TOOLS / "recompile_movie.cjs", src, dest, *args],
                   cwd=ROOT, env=env, check=True)


def run(script, *args):
    subprocess.run([sys.executable, "-I", TOOLS / script, *args], cwd=ROOT, check=True)


def prepare(files):
    deps.local(BUILD).mkdir(exist_ok=True)
    mark = BUILD / "converting"   # there only while this runs: a stopped build leaves it, and the next one starts over
    if mark.exists():
        for d in (GAME, MOVIES, TABLES):
            if d.exists():
                shutil.rmtree(deps.local(d))
    for d in (GAME, MOVIES, TABLES):
        if deps.local(d).exists():
            raise ValueError(f"{d.name} already exists. Use tools/build_win.py all for an existing "
                             "conversion or run from a clean checkout.")
    free = shutil.disk_usage(ROOT).free / 1e9
    if free < 1.0:
        raise ValueError(f"Needs 1 GB free on this drive while building, and it has {free:.1f} GB. "
                         "The finished game is about 130 MB.")
    took = {}

    def timed(name, job, *args):
        start = time.time()
        job(*args)
        took[name] = time.time() - start

    # The downloads and the three conversions run side by side: the conversions need only the converter.
    # What does not need the converted game is compiled meanwhile.
    mark.touch()
    (BUILD / "from-swf").touch()   # made by a player's build, so build_win.py tidies it at the end
    with ThreadPoolExecutor(6) as pool:
        game, extra, tables = GAME, MOVIES, TABLES
        for d in (game, extra, tables):
            d.mkdir()
        (game / "game.swf").write_bytes(files["game"])
        loads = [pool.submit(timed, "compiler and libraries", deps.get_tools),
                 pool.submit(timed, "runtime source", deps.get_runtime, game)]
        timed("converter", deps.get_converter)
        print("Converting the game (the longest wait: about a minute without news)", flush=True)

        def small():
            for name, args in (("sounds", ("snd_", "2000")), ("intro", ("jb_", "4000"))):
                (extra / f"{name}.swf").write_bytes(files[name])
                convert(extra / f"{name}.swf", extra / name, *args)

        def big():
            convert(game / "game.swf", game, "--tables", tables)   # its three giant tables go straight to small files
        parts = [pool.submit(timed, "converting the game", big), pool.submit(timed, "converting sounds and intro", small)]

        def early():
            for job in loads:
                job.result()
            run("build_win.py", "early")
            parts[1].result()
            run("build_win.py", "early", "--movies")
        for job in loads + parts + [pool.submit(timed, "compiling meanwhile", early)]:
            job.result()
        timed("game changes", run, "patch_game.py", game)
    print("Took, side by side: " + ", ".join(f"{name} {s:.0f} s" for name, s in took.items()), flush=True)
    mark.unlink()


def tidy():
    """Remove what only the build needed, so the game is all that stays. Set BBR_KEEP=1 to keep it."""
    if os.environ.get("BBR_KEEP") or (ROOT / ".git").exists():   # a Git checkout is where the port is made: it needs all of this
        return
    print("Removing build files (set BBR_KEEP=1 to keep them)", flush=True)
    for d in ("build/game", "build/movies", "build/tables-orig", "build/win/obj", "build/win/packed",
              "build/win/patched", "build/win/movies", "build/win/dedup", "build/win/lifted", "build/win/inc", "build/win/unity", "wintools", "recompiler"):
        shutil.rmtree(deps.local(ROOT / d), ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("swf", type=Path)
    parser.add_argument("--wrapper", type=Path, help="original bbr_k.swf when passing the inner game.swf")
    parser.add_argument("--check", action="store_true", help="verify input only, offline, without writing")
    parser.add_argument("--convert-only", action="store_true", help="make everything build_win.py needs, then stop: build/win/app stays as it is")
    args = parser.parse_args()
    files = movies(args.swf, args.wrapper)
    print("Verified Kongregate wrapper, game and sounds.", flush=True)
    if args.check:
        return
    if sys.platform != "win32" or sys.version_info < (3, 11) or struct.calcsize("P") != 8:
        raise ValueError("Requires 64-bit Python 3.11 or later on Windows x64")
    start = time.time()
    prepare(files)
    ready = time.time()
    print(f"Downloaded and converted in {(ready - start) / 60:.1f} minutes", flush=True)
    if args.convert_only:
        print("Next: python -I tools/build_win.py all --release")
        return
    run("build_win.py", "all")
    print(f"Whole build: {(time.time() - start) / 60:.1f} minutes", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"Build stopped. {e}")
