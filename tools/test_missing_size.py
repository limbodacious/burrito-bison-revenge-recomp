"""Does the build stop, and name the size, when a start picture is missing? No game, no window: stand-ins in scratch folders.
usage: python -I tools/test_missing_size.py [COMMIT]     (COMMIT: test that commit's scripts, not the ones here)
Real: paint_start.py, the end of build_win.py, the start and end of from_swf.py, Build.bat, and the painting loop with the file
writer of patch_sprites.py, compiled with a lowered limit. Stand-ins: the game around them, its shapes, the compiling and converting.
Needs wintools/ (python -I tools/get_wintools.py). Trap: every run leaves a folder of about 50 MB, build/kept-missing-size/run-*."""
import os, pathlib, re, shutil, subprocess, sys, textwrap, time
sys.dont_write_bytecode = True
R = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(R/"tools"))
from get_wintools import LLVM, compiler_env
SDL = R/"wintools/sdl3/SDL3-3.4.22/x86_64-w64-mingw32"; WG = R/"wintools/wgpu"
COMMIT = sys.argv[1] if len(sys.argv) > 1 else None
RUN = R/f"build/kept-missing-size/run-{time.strftime('%H%M%S')}-{COMMIT or 'here'}"
SMALL, MIDDLE, LARGE = SIZES = ["853x480", "1366x768", "1920x1080"]
bad = 0
def say(name, why=""):
    global bad; bad += bool(why)
    print(f"ERROR {name}: {' '.join(str(why).split())[:400]}" if why else f"PASS {name}", flush=True)

def script(name):
    if COMMIT is None: return (R/name).read_text(encoding="utf-8")
    return subprocess.run(["git", "-C", str(R), "show", f"{COMMIT}:{name}"], capture_output=True, check=True).stdout.decode().replace("\r\n", "\n")
def swap(t, old, new):
    assert t.count(old) == 1, f"{t.count(old)} of {old!r}, wanted 1: change this test with the script"
    return t.replace(old, new)

# The stand-in game. act.txt: one line a size, "<size or *> <what it does>".
FAKE = r'''#include <windows.h>
#include <winioctl.h>
#include <stdio.h>
#include <string.h>
static void add(const char* path, const char* size, int n)
{
	FILE* f = fopen(path, "ab");
	if (f == NULL) ExitProcess(9);
	for (int i = 0; i < n; i++) fprintf(f, "[%s]", size);
	fclose(f);
}
int main(void)
{
	char path[600], want[64], act[64] = "", line[200];
	const char *size = getenv("BBR_PAINT_FOR"), *dir = getenv("SWF_SO_STORE_DIR");
	if (size == NULL || dir == NULL || getenv("BBR_PAINT") == NULL) return 8;
	int w = 0, h = 0;
	sscanf(size, "%dx%d", &w, &h);
	snprintf(path, sizeof(path), "%s/sprites.bin", dir);
	FILE* f = fopen("act.txt", "r");
	while (f != NULL && act[0] == 0 && fgets(line, sizeof(line), f) != NULL)
	{
		char what[64];
		if (sscanf(line, "%63s %63s", want, what) == 2 && (!strcmp(want, "*") || !strcmp(want, size))) strcpy(act, what);
	}
	if (f != NULL) fclose(f);
	f = fopen("tried.txt", "a"); fprintf(f, "%s\n", size); fclose(f);
	if (!strcmp(act, "refuse")) { fprintf(stderr, "paint: the list is for other game data (this game: 1)\n"); return 3; }
	if (!strcmp(act, "crash")) { add(path, size, 50); TerminateProcess(GetCurrentProcess(), 0xC0000005u); }
	if (!strcmp(act, "halfway")) { add(path, size, 50); return 0; }
	if (!strcmp(act, "crash-after-word")) { add(path, size, 50); fprintf(stderr, "paint: 100 of 100 for %d x %d\n", w, h); fflush(stderr); TerminateProcess(GetCurrentProcess(), 0xC0000005u); }
	if (!strcmp(act, "hang")) { add(path, size, 50); Sleep(60000); }
	if (!strcmp(act, "short")) { add(path, size, 90); fprintf(stderr, "paint: 90 of 100 for %d x %d\n", w, h); return 0; }
	if (!strcmp(act, "none")) { add(path, size, 1); fprintf(stderr, "paint: 0 of 100 for %d x %d\n", w, h); return 0; }
	if (strcmp(act, "no-file")) add(path, size, 100);
	if (!strcmp(act, "huge"))   // 141 MB that take no room on the disk
	{
		DWORD got; LARGE_INTEGER to; to.QuadPart = 141ll << 20;
		HANDLE o = CreateFileA(path, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
		if (!DeviceIoControl(o, FSCTL_SET_SPARSE, NULL, 0, NULL, 0, &got, NULL)) return 7;
		SetFilePointerEx(o, to, NULL, FILE_BEGIN); SetEndOfFile(o); CloseHandle(o);
	}
	fprintf(stderr, "other words\npaint: 100 of 100 for %d x %d\n", w, h);
	return 0;
}
'''

# The game around the real painting loop. A shape's first number says what it is; its scale says how large.
AROUND = r'''#include <windows.h>
#include <SDL3/SDL.h>
#include <webgpu/webgpu.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32; typedef uint8_t u8;
typedef struct { u32 a, b; } HqsRow; typedef struct { int x0, x1; } HqsSub;
typedef struct { double width, height; const void* shape_data; size_t shape_data_size; } WebGPURenderContext;
static u32 hqs_clock = 1000; static double lqs_stage_o[2];
static double lqs_rhe(double v) { return nearbyint(v); }
static void* hqs_grow(void* p, size_t* cap, size_t need, size_t each)
{
	if (need <= *cap) return p;
	void* n = realloc(p, (need * 2 + 64) * each);
	if (n != NULL) *cap = need * 2 + 64;
	return n;
}
@TYPES@
static void spr_drop(void) {}
static void spr_push(SprWork* w) { (void) w; }
static int spr_pending(const SprShape* sh, int part) { (void) sh; (void) part; return 0; }
static void spr_pend(uint64_t a, uint64_t b, int part, double px) { (void) a; (void) b; (void) part; (void) px; }
static int spr_store(WebGPURenderContext* ctx, SprShape* sh, SprItem it, const u32* px) { (void) ctx; (void) sh; (void) it; (void) px; return 0; }
static SprShape* spr_shape(uint64_t a, uint64_t b)
{
	static SprShape all[64];
	if (a == 66) return NULL;   // no place for it
	for (int i = 0; i < 64; i++)
	{
		if (!all[i].set) { all[i].set = 1; all[i].a = a; all[i].b = b; }
		if (all[i].a == a && all[i].b == b) return &all[i];
	}
	return NULL;
}
static SprJob* spr_fill(const SprWork* work, int i, int* bad)   // noise, so that it stays large in the file
{
	const SprPiece* p = &work->piece[i];
	const size_t n = (size_t) p->W * (size_t) p->H;
	for (int busy = 1; busy; )   // the small test must not end before the writer has begun
	{
		SDL_LockMutex(g_spr.lock); busy = g_spr.job_bytes != 0; SDL_UnlockMutex(g_spr.lock);
		if (busy) SDL_Delay(1);
	}
	SprJob* j = calloc(1, sizeof(SprJob) + n * 4);
	*bad = work->a == 77;
	if (j == NULL || *bad) { free(j); return NULL; }
	j->r = p->rec; j->saved = -1; j->made = 1;
	u32 v = 1; for (size_t q = 0; q < n; q++) { v = v * 1664525u + 1013904223u; j->px[q] = v; }
	return j;
}
@WORK@
static SprWork* sized(SprShape* sh, const SprEl* e, int pieces)
{
	SprWork* w = spr_work_new(sh, 1, pieces);
	w->box[0] = w->box[1] = 0; w->box[2] = (int) (4 * e->kd[0]); w->box[3] = (int) (4 * e->kd[4]);
	return w;
}
static SprWork* spr_tiles_work(WebGPURenderContext* ctx, SprShape* sh, const SprEl* e, const int (*tile)[2], int n)
{
	(void) ctx;
	SprWork* w = sized(sh, e, n);
	for (int i = 0; i < n; i++)
	{
		SprPiece* p = &w->piece[i];
		p->clipped = 1; p->tile = SPR_TILE_PART + 1000 * (tile[i][1] + 500) + tile[i][0] + 500;
		for (int c = 0; c < 2; c++) { p->clip[c] = tile[i][c] * SPR_TILE - 2; p->clip[2 + c] = (tile[i][c] + 1) * SPR_TILE + 2; }
	}
	return w;
}
static int spr_paint(WebGPURenderContext* ctx, SprShape* sh, const SprEl* el, int n, int part, double grow, const int* clip, int now)
{
	(void) n; (void) grow;
	if (el->offset == 88) { sh->plain = 1; return -1; }
	SprWork* w = sized(sh, el, 1);
	w->piece[0].rec.part = part;
	if (clip != NULL) { w->piece[0].clipped = 1; memcpy(w->piece[0].clip, clip, 16); }
	return spr_work_go(ctx, sh, w, now);
}
static int spr_box(const WebGPURenderContext* ctx, SprEl* e)
{
	(void) ctx;
	for (int c = 0; c < 2; c++) { e->box[c] = e->frame[c]; e->box[2 + c] = e->frame[c] + e->kd[4 * c]; }
	return 1;
}
@BAKE@
int main(void)
{
	char path[600]; int w = 0, h = 0;
	sscanf(getenv("BBR_PAINT_FOR"), "%dx%d", &w, &h);
	snprintf(path, sizeof(path), "%s/sprites.bin", getenv("SWF_SO_STORE_DIR"));
	WebGPURenderContext ctx = { w, h, NULL, 1u << 20 };
	const u32 head[4] = { SPR_MAGIC, SPR_VERSION, (u32) sizeof(SprRec), 0 };
	g_spr.io = SDL_IOFromFile(path, "r+b");
	if (g_spr.io == NULL) { g_spr.io = SDL_IOFromFile(path, "w+b"); SDL_WriteIO(g_spr.io, head, 16); }
	g_spr.end = SDL_GetIOSize(g_spr.io);
	g_spr.lock = SDL_CreateMutex(); g_spr.disk = SDL_CreateMutex(); g_spr.more = SDL_CreateCondition();
	g_spr.job_end = &g_spr.job; g_spr.file = 1; g_spr.bake = 1; g_spr.list_sum = 0xabc;
	g_spr.size[0] = w; g_spr.size[1] = h;
	g_spr.thread = SDL_CreateThread(spr_writer, "sprites", NULL);
	spr_bake(&ctx, getenv("BBR_PAINT"));
	return 5;
}
'''

def painter(limit, file_max):
    """AROUND with the real painting code of patch_sprites.py in it. Both limits in bytes."""
    t = script("tools/patch_sprites.py")
    def block(a, b): i = t.index(a); return t[i:t.index(b, i)]
    def func(name):
        m = re.search(rf"^static [^\n;]*\b{name}\([^;{{]*\)\n\{{\n.*?^\}}\n", t, re.S | re.M)
        assert m, f"no {name}() in patch_sprites.py: change this test with the script"
        return m[0]
    types = swap(block("#define SPR_PAGE 2048", "static void spr_drop(void);"), "(190ll << 20)", f"{file_max}ll")
    types += func("spr_mix") + "".join(re.findall(r"^#define SPR_(?:MAGIC|TILE|TILE_PART) .*\n|^static u32 spr_head\(.*\n|^static int spr_head_of\(.*\n", t, re.M))
    work = "".join(map(func, ("spr_pack", "spr_writer", "spr_index", "spr_send", "spr_save", "spr_close", "spr_finish", "spr_work_free",
                              "spr_work_new", "spr_work_ready", "spr_work_go")))
    bake = "".join(map(func, ("spr_bake_tiles", "spr_bake_place"))) + swap(func("spr_bake"), "(140ll << 20)", f"{limit}ll")
    return AROUND.replace("@TYPES@", types).replace("@WORK@", work).replace("@BAKE@", bake)

def program(name, code):
    c, exe = RUN/f"{name}.c", RUN/f"{name}.exe"; c.write_text(code, encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM/"bin/x86_64-w64-mingw32-clang.exe"), "-O1", "-w", "-Werror=implicit-function-declaration", f"-I{SDL/'include'}", f"-I{WG/'include'}",
                        str(c), "-o", str(exe), "-Wl,--subsystem,windows", f"-L{SDL/'lib'}", "-lSDL3"], env=compiler_env(), capture_output=True, text=True, errors="replace")
    assert r.returncode == 0, f"{name}.c does not compile: {r.stderr[:600]}"
    return exe

class Project:
    """A project folder that is all scratch: the real scripts, with the long steps before the pictures left out."""
    made = 0
    def __init__(self, game, *acts, listed="pictures abc\n"):
        Project.made += 1; top = self.top = RUN/f"{Project.made:02}"
        for d in ("tools", "winport", "build/win/app"): (top/d).mkdir(parents=True)
        self.start, self.tried = top/"build/win/app/sprites-start.bin", top/"tried.txt"
        self.act(*acts); (top/"winport/pictures.txt").write_text(listed, newline="\n")
        if game:
            os.link(game, top/"build/win/app/BurritoBisonRevenge.exe"); os.link(RUN/"SDL3.dll", top/"build/win/app/SDL3.dll")
        def put(name, text): (top/name).write_text(text, encoding="utf-8", newline="\r\n" if name.endswith(".bat") else "\n")
        put("tools/paint_start.py", swap(script("tools/paint_start.py"), "timeout=400)", "timeout=4)"))
        put("tools/get_wintools.py", script("tools/get_wintools.py"))
        end = script("tools/build_win.py"); end = textwrap.dedent(end[end.index("    import paint_start\n"):])
        put("tools/build_win.py", f"""import os, pathlib, sys, time
sys.dont_write_bytecode = True
ROOT = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT/"tools"))
def step(name): print(name, flush=True)
import paint_start; paint_start.screens = lambda: {[tuple(map(int, s.split("x"))) for s in SIZES]}
{end}print("THE BUILD REACHED ITS END")
""")
        first = 'if __name__ == "__main__":\n'
        put("tools/from_swf.py", swap(script("tools/from_swf.py"), first, '''movies = lambda *a: {}
def prepare(files): GAME.mkdir(parents=True); (GAME / "game.swf").write_bytes(b"x"); (BUILD / "from-swf").touch()
''' + first))
        put("Build.bat", script("Build.bat").replace("\r\n", "\n"))
    def act(self, *lines): (self.top/"act.txt").write_text("\n".join(lines) + "\n")
    def ran(self, cmd):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BBR_", "SWF_"))} | {"NOPAUSE": "1"}
        r = subprocess.run(cmd, cwd=self.top, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
        return r.returncode, r.stdout + r.stderr
    def built(self): return self.ran([sys.executable, "-I", "tools/build_win.py", "all"])
    def bat(self): return self.ran(["cmd", "/c", ".\\Build.bat", "x.swf"])
    def fine(self, got):
        code, said = got
        return f"it stopped, code {code}: {said}" if code or "THE BUILD REACHED ITS END" not in said else "" if self.start.exists() else "no picture file"

def stopped(got, *names, why="", end="THE BUILD REACHED ITS END"):
    """What is wrong with a build that should have stopped and named these sizes."""
    code, said = got; line = " ".join(re.findall(r"^ERROR .*", said, re.M))
    if code == 0: return "the build ended as a success: " + said
    if end in said: return "it went on after the failure: " + said
    if "Traceback" in said: return "it broke instead of saying why: " + said[-300:]
    if not all(n in line for n in names): return f"no ERROR line names {', '.join(names)}: {said}"
    return "" if why in line else f"the ERROR line does not say {why!r}: {line}"

def main():
    shutil.copy2(SDL/"bin/SDL3.dll", RUN/"SDL3.dll"); fake = program("fake", FAKE)
    p = Project(fake); say("a complete set passes", p.fine(p.built()))
    text = p.start.read_bytes() if p.start.exists() else b""
    say("the complete file holds every size", "" if all(text.count(f"[{s}]".encode()) == 100 for s in SIZES) else "a size is not in it")
    got = p.built(); say("a complete file is not painted again", p.fine(got) or ("the game was started again" if len(p.tried.read_text().split()) != 3 else ""))
    whole = p.start.read_bytes()
    for name, left in (("a one-byte file", b"x"), ("half a file", whole[:len(whole) // 2]), ("a file with one wrong byte", b"?" + whole[1:])):
        p.start.write_bytes(left); got = p.built()
        say(f"{name}, newer than the rest, is painted again", p.fine(got) or ("" if p.start.read_bytes() == whole else "it was taken for complete"))
    p.ran([sys.executable, "-I", "tools/paint_start.py", SMALL]); got = p.built()
    say("a file painted for one size only is painted again", p.fine(got) or ("" if p.start.read_bytes() == whole else "it was taken for complete"))
    p.ran([sys.executable, "-I", "tools/paint_start.py", SMALL]); p.act(f"{LARGE} short")
    say("a file painted for one size only does not hide a failure", stopped(p.built(), LARGE))
    say("a complete set that ends past 140 MB passes", (lambda p: p.fine(p.built()))(Project(fake, f"{LARGE} huge")))
    for name, does, why, sizes in (
            ("the game refuses one size", "refuse", "other game data", (SMALL, LARGE)), ("one size misses pictures", "short", "90 of 100", (SMALL, LARGE)),
            ("the game crashes", "crash", "0xc0000005", (SMALL, LARGE)), ("the game crashes after its last word", "crash-after-word", "0xc0000005", (MIDDLE,)),
            ("one size gets no picture at all", "none", "0 of 100", (MIDDLE,)), ("the game stops halfway without a word", "halfway", "", (MIDDLE,)),
            ("the game hangs", "hang", "no answer", (MIDDLE,)), ("the game says done but wrote nothing", "no-file", "", (MIDDLE,))):
        for size in sizes:
            p = Project(fake, f"{size} {does}"); got = p.built()
            say(f"{name}, {size}", stopped(got, size, why=why) or ("an incomplete file was put beside the game" if p.start.exists() else ""))
    for does in ("refuse", "short", "crash"):
        got = Project(fake, f"* {does}").built()
        say(f"all sizes fail ({does})", stopped(got, SMALL) or ("" if all(s in got[1] for s in SIZES) else "not every size is named: " + got[1]))
    say("there is no game program", stopped(Project(None).built(), SMALL))

    old = b"old and complete"
    for does, size in (("crash", SMALL), ("crash", LARGE), ("short", MIDDLE)):
        p = Project(fake, f"{size} {does}"); p.start.write_bytes(old); os.utime(p.start, (1e9, 1e9)); one, two = p.built(), p.built()
        why = stopped(one, size) or stopped(two, size) and "the second try: " + stopped(two, size)
        say(f"an older complete file does not hide a failure ({does}, {size})", why or ("" if p.start.read_bytes() == old else "it was replaced by an incomplete one"))
    p.start.write_bytes(old); os.utime(p.start, (1e9, 1e9)); p.act(); got = p.built()
    say("the next good build replaces the older file", p.fine(got) or ("it is still the old one" if p.start.read_bytes() == old else ""))

    p = Project(fake, f"{MIDDLE} short"); game = p.top/"build/game"; done = "Done: build"
    say("Build.bat, first build: a missing picture stops it", stopped(p.bat(), MIDDLE, end=done) or ("" if game.exists() else "the build files were thrown away"))
    game.mkdir(exist_ok=True); (p.top/"build/from-swf").touch()   # the older scripts have thrown them away by now
    if p.start.exists(): os.utime(p.start, (1e9, 1e9))
    say("Build.bat, second build: a missing picture stops it", stopped(p.bat(), MIDDLE, end=done))
    p = Project(fake); code, said = p.bat()
    say("Build.bat: a complete set passes", f"code {code}: {said}" if code or done not in said or not p.start.exists() else "" if not (p.top/"build/game").exists() else "the build files were left behind")

    # The real painting loop: shapes for a stage 1080 px high. The file gets to about 1.0, 3.5 and 6.5 MB after the three sizes.
    def line(kind, a, w, h, more=""): return f"{kind} {a} 1 -1 {w} 0 0 0 {h} 0 1 1{more}\n"
    good = "pictures abc\nK 1 2\n" + line("C", 2, 2100, 100, " 0 0 900 100") + line("T", 3, 2100, 300, " 0 0 1000 300") + f"G 4 1 2 {'1 1 150 0 0 0 150 0 1 1 ' * 2}\n" \
        + "".join(line("S", 1, 200, 200) for _ in range(8))
    MB = 1 << 20; roomy = program("roomy", painter(140 * MB, 190 * MB))
    def real(name, exe, listed, *names, why=""):
        p = Project(exe, listed=listed); got = p.built()
        say(f"real painting: {name}", stopped(got, *names, why=why) if names else p.fine(got))
    real("a complete set passes", roomy, good)
    real("what is too large for a page, or a plain box, is not missing", roomy, good + line("S", 5, 4000, 300) + line("S", 88, 9, 9) * 2)
    for name, a in (("no place for a shape", 66), ("a shape that cannot be painted", 77), ("a shape outside the game's data", 99999999)):
        real(name, roomy, good + line("S", a, 50, 50), SMALL, why="11 of 12")
    real("a wide picture whose tiles cannot be painted", roomy, good + line("T", 77, 5000, 300, " 0 0 1000 300"), SMALL, why="11 of 12")
    real("a list of another game", roomy, good.replace("abc", "abd"), SMALL, why="other game data")
    real("past the limit it leaves pictures out", program("limit", painter(4 * MB, 190 * MB)), good, LARGE, why="left out because the picture file passed 140 MB")
    real("the file does not take a picture", program("full", painter(140 * MB, 4 * MB)), good, LARGE, why="not written")

if __name__ == "__main__":
    RUN.mkdir(parents=True)
    try: main()
    except Exception as e: say("the test could run to its end", f"{type(e).__name__}: {e}")
    sys.exit(bad > 0)
