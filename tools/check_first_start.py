"""Check FirstStart.exe without the game: wrong, missing and damaged SWFs, then it turns bbr_k.swf into game-data files, and
each must match the build's own. A tiny program with the game's loader stands in for the game: it starts FirstStart.exe when
files are missing or old, and writes down how it was asked to paint. usage: python -I tools/check_first_start.py   (no windows; about two minutes)"""
import os, pathlib, shutil, subprocess, sys, tempfile, time, zlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import art, build_first_start, game_data
from get_wintools import LLVM, ZLIB, compiler_env
SWF, PACKED = ROOT / "build/movies/intro.swf", ROOT / "build/win/packed"
WIN, TAB, GEN = ROOT / "build/win", ROOT / "build/tables-orig", ROOT / "build/win/movies"
Z = ZLIB if ZLIB.is_dir() else ROOT / "emsdk/upstream/emscripten/cache/ports/zlib/zlib-1.3.1"
STAND_IN = r"""#include <stdio.h>
#include <stdlib.h>
int main(void)
{
	const char *list = getenv("BBR_PAINT"), *dir = getenv("SWF_SO_STORE_DIR");
	if (!list) { puts("started"); return getenv("SWF_OF_THE_PLAYER") == NULL; }
	char path[300], first = 0;
	FILE* f = fopen(list, "rb");
	if (!f || fread(&first, 1, 1, f) != 1 || getenv("SWF_OF_THE_PLAYER")) return 5;
	fclose(f);
	snprintf(path, sizeof path, "%s/sprites.bin", dir);
	f = fopen(path, "ab");
	fprintf(f, "%s %s %s %s\n", getenv("BBR_PAINT_FOR"), getenv("BBR_WIDE"), getenv("BBR_MUTE"), getenv("BBR_REMOTE"));
	return fclose(f) || getenv("BBR_FAIL");
}
"""
bad = 0


def say(name, why=""):
    global bad
    bad += bool(why)
    print(f"ERROR {name}: {why}" if why else f"PASS {name}", flush=True)


def run(exe, *args, **more):
    """code, seconds, what it said"""
    began = time.time()
    r = subprocess.run([str(exe), *map(str, args)], env=os.environ | {"BBR_REMOTE": "1"} | more, capture_output=True, text=True, errors="replace", timeout=900)
    return r.returncode & 0xffffffff, time.time() - began, (r.stdout + r.stderr)[-600:]


def stand_in(app, tmp):
    """The game's loader in a small program, under the game's name."""
    big = game_data.tables((TAB / "big_tables.S").read_text(), TAB)
    blocks = {n: WIN / "lifted" / f"{n}.bin" for n in ("art_intro", "art_intro_timeline", "art_game", "art_game_timeline")}
    (tmp / "room.S").write_text(game_data.room(big | blocks | game_data.tables((GEN / "movie_data.S").read_text(), GEN)) + art.names(blocks), newline="\n")
    (tmp / "main.c").write_text(STAND_IN)
    r = subprocess.run([str(LLVM / "bin/x86_64-w64-mingw32-clang.exe"), "-O2", "-w", f"-I{WIN / 'inc'}", f"-I{Z}", f"-I{ROOT / 'winport'}", str(tmp / "main.c"), str(ROOT / "winport/win_game_data.c"),
                        str(tmp / "room.S"), *(str(f) for f in sorted(Z.glob("*.c")) if not f.stem.startswith("gz")), "-o", str(app / "BurritoBisonRevenge.exe")],
                       env=compiler_env(), capture_output=True, text=True, errors="replace")
    if r.returncode: sys.exit("ERROR the stand-in does not compile: " + r.stderr[-2000:])
    return app / "BurritoBisonRevenge.exe"


with tempfile.TemporaryDirectory(dir=ROOT / "build/win", prefix="first-start-", ignore_cleanup_errors=True) as tmp:
    app = pathlib.Path(tmp) / "Spiel \u00fc \u6f22"   # letters a Windows path may hold
    app.mkdir()
    exe = build_first_start.make(app)
    print(f"{exe.stat().st_size} bytes")
    to = app / game_data.FOLDER
    code, _, said = run(exe, "--quiet")
    say("no SWF is refused", "" if code == 2 and "no bbr_k.swf" in said and not to.exists() else f"code {code} {said}")
    wrong = app / "wrong.swf"
    whole = SWF.read_bytes()
    for what, data in (("damaged", whole[:5000] + bytes([whole[5000] ^ 1]) + whole[5001:]), ("short", whole[:-1]), ("long", whole + b"\0"), ("empty", b"")):
        wrong.write_bytes(data)
        code, _, said = run(exe, "--quiet")
        say(f"a {what} SWF is refused", "" if code == 2 and not to.exists() else f"code {code} {said}")
    shutil.copyfile(SWF, app / "my game.swf")
    game = stand_in(app, pathlib.Path(tmp))
    code, took, said = run(game, SWF_OF_THE_PLAYER="1")
    say("the game starts from the player's SWF alone", "" if code == 0 and "started" in said else f"code {code:#x} {said}")
    print(f"{took:.0f} s on the clock")
    painted = (app / "save/sprites.bin").read_text().splitlines() if (app / "save/sprites.bin").exists() else []
    print("painted for", painted)
    say("pictures are painted for the first window and this screen", "" if len(painted) >= 2 and painted[0] == "853x480 1 1 1" else "no")
    say("nothing else is left behind", "" if {f.name for f in app.iterdir()} == {"FirstStart.exe", "BurritoBisonRevenge.exe", "my game.swf", "wrong.swf", "save", "game-data"} else str([f.name for f in app.iterdir()]))
    want = {game_data.SWF: whole} | {f.name: f.read_bytes() for f in PACKED.glob("*.z6") if f.name.startswith(("art_", "shape_data", "path_data", "transform_data"))}
    got = {f.name: f.read_bytes() for f in to.iterdir()} if to.exists() else {}
    say("the right files are there", "" if set(got) == set(want) else f"{sorted(set(got) ^ set(want))}")
    for name in sorted(set(want) & set(got)):
        same = got[name] == want[name] or name.endswith("z6") and zlib.decompress(got[name]) == zlib.decompress(want[name])
        say(f"{name} holds the same, {len(got[name])} bytes", "" if same else "different")
    code, took, said = run(game)
    say("the second start does not convert again", "" if "started" in said and took < 15 else f"{took:.0f} s {said}")
    old = to / "art_intro.1.z6"
    old.write_bytes(old.read_bytes()[:-1] + b"?")
    (app / "save/sprites.bin").write_text("mine")
    code, took, said = run(game, BBR_FAIL="1", SWF_OF_THE_PLAYER="1")
    say("a file of another version is made again", "" if "started" in said and old.read_bytes() == got[old.name] else f"code {code:#x} {said}")
    (app / "wrong.swf").write_bytes(b"")
    for f in (old, to / game_data.SWF, app / "my game.swf"): f.write_bytes(b"short")
    code, _, said = run(game)
    say("no SWF any more: the game stops", "" if code == 3 and "started" not in said else f"code {code:#x} {said}")
sys.exit(1 if bad else 0)
