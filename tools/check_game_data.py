"""Check winport/win_game_data.c without the game: a tiny program with the same loader reads the same files, and every byte
it holds in memory must match the conversion's own tables and SWFs. Then each file is left out and damaged in turn.
usage: python -I tools/check_game_data.py      (never opens the game or a window; about a minute)"""
import os, pathlib, subprocess, sys, tempfile, time, zlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import art, game_data
from get_wintools import LLVM, ZLIB, compiler_env
TAB, MOV, GEN, WIN = ROOT / "build/tables-orig", ROOT / "build/movies", ROOT / "build/win/movies", ROOT / "build/win"
Z = ZLIB if ZLIB.is_dir() else ROOT / "emsdk/upstream/emscripten/cache/ports/zlib/zlib-1.3.1"
CC = str(LLVM / "bin/x86_64-w64-mingw32-clang.exe")
ENV = compiler_env()
bad = 0


def say(name, why=""):
    global bad
    bad += bool(why)
    print(f"ERROR {name}: {why}" if why else f"PASS {name}", flush=True)


with tempfile.TemporaryDirectory(dir=WIN, prefix="check-data-", ignore_cleanup_errors=True) as tmp:
    T = pathlib.Path(tmp)
    big = game_data.tables((TAB / "big_tables.S").read_text(), TAB)
    blocks = {n: WIN / "lifted" / f"{n}.bin" for n in ("art_intro", "art_intro_timeline", "art_game", "art_game_timeline")}   # build_win.py made them
    big |= blocks
    movie = game_data.tables((GEN / "movie_data.S").read_text(), GEN)
    packed = WIN / "packed"
    for name, src in big.items(): game_data.press(name, src, packed)
    swfs = [(MOV / "intro.swf").read_bytes(), (ROOT / "build/game/game.swf").read_bytes(), (MOV / "sounds.swf").read_bytes()]
    (T / "game_data.h").write_text(game_data.header(big, packed, *swfs))
    (T / "room.S").write_text(game_data.room(big | movie) + art.names(blocks), newline="\n")
    names = {n: f.stat().st_size for n, f in (big | movie).items()}
    (T / "main.c").write_text("#include <stdio.h>\n#include <zlib.h>\n" + "".join(f"extern unsigned char {n}[];\n" for n in names)
        + "int main(void)\n{\n" + "".join(f'\tprintf("{n} %lu\\n", crc32(0, {n}, {s}));\n' for n, s in names.items()) + "\treturn 0;\n}\n")
    zlib_c = [str(f) for f in sorted(Z.glob("*.c")) if not f.stem.startswith("gz")]
    r = subprocess.run([CC, "-O2", "-Wall", "-Wno-deprecated-non-prototype", f"-I{T}", f"-I{Z}", f"-I{ROOT / 'winport'}", str(T / "main.c"),
                        str(ROOT / "winport/win_game_data.c"), str(T / "room.S"), *zlib_c, "-o", str(T / "load.exe")],
                       env=ENV, capture_output=True, text=True, errors="replace")
    if r.returncode: sys.exit("ERROR compile: " + r.stderr[-2500:])
    if "win_game_data.c" in r.stderr: print(r.stderr[:1500])
    game_data.deliver(big, packed, MOV / "intro.swf", T)
    size = (T / "load.exe").stat().st_size
    say("the program holds no game data", "" if size < 1_000_000 else f"{size} bytes")

    def load():
        return subprocess.run([str(T / "load.exe")], env=os.environ | {"BBR_REMOTE": "1"}, capture_output=True, text=True, errors="replace", timeout=60)
    began = time.time(); r = load(); took = time.time() - began
    got = dict(line.split() for line in r.stdout.splitlines())
    say("the program starts", "" if r.returncode == 0 else f"code {r.returncode} {r.stderr[:300]}")
    for name, f in (big | movie).items():
        say(f"{name} is the same, {names[name]} bytes", "" if got.get(name) == str(zlib.crc32(f.read_bytes())) else f"got {got.get(name)}")
    print(f"start took {took:.2f} s with its own check of the bytes")

    for f in sorted((T / game_data.FOLDER).iterdir()):
        whole = f.read_bytes()
        middle, end = bytearray(whole), bytearray(whole)
        middle[len(whole) // 2] ^= 255
        end[-1] ^= 1
        for what, data in (("damaged in the middle", middle), ("damaged at the end", end), ("cut short", whole[:-1000]), ("empty", b""), ("too long", whole + bytes(200_000_000 if f.suffix == ".z6" and "shape" in f.name else 30_000_000))):
            f.write_bytes(data); r = load()
            say(f"{f.name} {what} is refused", "" if r.returncode == 3 and f.name in r.stderr else f"code {r.returncode} {r.stderr[:200]}")
        f.write_bytes(whole)
        os.replace(f, T / "away"); r = load()
        say(f"{f.name} missing is refused", "" if r.returncode == 3 and "missing" in r.stderr else f"code {r.returncode} {r.stderr[:200]}")
        os.replace(T / "away", f)
    say("whole files start again", "" if load().returncode == 0 else "no")
sys.exit(bad > 0)
