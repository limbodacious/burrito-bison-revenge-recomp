"""Build the game as a Windows program with the compiler in wintools/.
usage: python -I tools/build_win.py [runtime|all|early] [--jobs N]
runtime = compile everything except the recompiled game code (finds porting errors fast); all = everything, then link;
early = what does not need the converted game, for from_swf.py to run beside the conversion (--movies: the small movies are ready).
Only files that changed (or whose compile command changed) are compiled again."""
import sys, os, re, struct, shutil, subprocess, pathlib, time, hashlib, zlib
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
B, TAB, OUT = ROOT/"build/game", ROOT/"build/tables-orig", ROOT/"build/win"
RT, OBJ, PAT, PORT = B/"runtime", OUT/"obj", OUT/"patched", ROOT/"winport"
MODE = sys.argv[1] if len(sys.argv) > 1 else "all"
JOBS = int(sys.argv[sys.argv.index("--jobs")+1]) if "--jobs" in sys.argv else os.cpu_count() or 2
sys.path.insert(0, str(ROOT/"tools"))
import guard
if __name__ == "__main__":   # a first build writes about 1 GB; from_swf.py has already checked the space for its own
    guard.heavy("the build", 0.3 if (ROOT/"build/from-swf").exists() else 0.6 if OBJ.is_dir() and len(list(OBJ.glob("*.o"))) > 500 else 1.6)
from get_wintools import LLVM, ZLIB, compiler_env
from from_swf import read_swf, verify
swf = B/"game.swf"
full = struct.unpack("<I", verify(read_swf(swf), "game")[4:8])[0]
CC = str(LLVM/"bin/x86_64-w64-mingw32-clang.exe")
SDL = ROOT/"wintools/sdl3/SDL3-3.4.22/x86_64-w64-mingw32"; WG = ROOT/"wintools/wgpu"
Z = ZLIB if ZLIB.is_dir() else ROOT/"emsdk/upstream/emscripten/cache/ports/zlib/zlib-1.3.1"
if not (Z/"zlib.h").is_file(): sys.exit("Missing zlib. Run tools/get_wintools.py first.")
ENV = compiler_env()
OBJ.mkdir(parents=True, exist_ok=True)
STEP = [time.time()]
def step(name):   # says how long each part of the build took
    print(f"{name}: {time.time() - STEP[0]:.0f} s", flush=True); STEP[0] = time.time()
subprocess.run([sys.executable, "-I", str(ROOT/"tools/patch_win.py"), str(B), str(PAT)], check=True)

rt_c = re.search(r"RUNTIME_C=\((.*?)\)", (B/"build.sh").read_text(encoding="utf-8"), re.S)[1].split()
rt = [RT/"main.c"] + [RT/"src"/f for f in rt_c] + [RT/"lib/c-hashmap/map.c", RT/"lib/o1heap/o1heap.c"]
for d in ("third_party/libtess2", "src/avm2", "third_party/quickjs-libregexp", "third_party/lzma"): rt += sorted((RT/d).glob("*.c"))
rt = {f.stem: f for f in rt}
del rt["audio_output_web"]   # winport/win_audio.c is the Windows one
rt.update({f.stem: f for f in PAT.glob("*.c")})
rt.update({f.stem: f for f in PORT.glob("*.c")})
rt.update({"z_"+f.stem: f for f in Z.glob("*.c") if not f.stem.startswith("gz")})
MOV, GEN = ROOT/"build/movies", OUT/"movies"   # the game's extra Flash files
MOVIES = MODE != "early" or "--movies" in sys.argv
if MOVIES:
    subprocess.run([sys.executable, "-I", str(ROOT/"tools/gen_movies.py"), str(GEN)], check=True)
    movie_c = sorted(f for m in ("sounds", "intro") for f in MOV.glob(f"{m}/RecompiledABC/*.c") if not f.stem.endswith("_registry"))
    rt.update({f.stem: f for f in [*movie_c, *sorted(GEN.glob("*.c"))]})
s = (TAB/"big_tables.S").read_text() if MODE != "early" else ""
s = re.sub(r"\.section [^\n]*", ".data", s); s = re.sub(r"\n\s*\.(type|size) [^\n]*", "", s)
# The big data goes into the program compressed and is unpacked at start, which halves the program's size.
PACK = OUT/"packed"; PACK.mkdir(parents=True, exist_ok=True); packed = []
def write_new(path, text):
    if not path.exists() or path.read_text() != text: path.write_text(text, newline="\n")
SPLIT = {"path_data": 12}   # stored column by column, which packs a third smaller
REMADE = {"bbr_snd_raw": "bbr_snd_image", "bbr_jb_raw": "bbr_jb_image"}   # a movie's file is its unpacked form packed again, so it is made, not stored
remade, sizes = [], {}
def place(sym): return PACK/f"{sym}.{SPLIT.get(sym, 1)}.z6"   # the name says how it was packed, so another way means another file
def press(sym, src):
    k, z = SPLIT.get(sym, 1), place(sym)
    if not z.exists() or z.stat().st_mtime < src.stat().st_mtime:
        data = src.read_bytes()
        z.write_bytes(zlib.compress(b"".join(data[i::k] for i in range(k)), 6))   # 9 takes three times as long and saves nothing
INCBIN = r'(?m)^(\w+):\n\t\.incbin "([^"]+)"'
def pack(asm):
    out = []
    for sym, name in re.findall(INCBIN, asm):
        src = TAB/name; size = sizes[sym] = src.stat().st_size
        out.append(f'\t.bss\n\t.globl {sym}\n\t.p2align 4\n{sym}:\n\t.space {size}\n')
        if sym in REMADE: remade.append((sym, REMADE[sym], zlib.crc32(src.read_bytes()))); continue
        k, z = SPLIT.get(sym, 1), place(sym)
        packed.append((sym, size, z.stat().st_size, k))
        out.append(f'\t.section .rdata,"dr"\n\t.globl packed_{sym}\npacked_{sym}:\n\t.incbin "{z.as_posix()}"\n')
    return "".join(out)
step("changes to the runtime")
bt, md = OUT/"big_tables.S", OUT/"movie_data.S"
if MOVIES:
    m = (GEN/"movie_data.S").read_text()
    with ThreadPoolExecutor(JOBS) as ex:   # side by side
        list(ex.map(lambda x: x[0] in REMADE or press(x[0], TAB/x[1]), re.findall(INCBIN, s) + re.findall(INCBIN, m)))
    write_new(md, pack(m) if MODE == "early" else (write_new(bt, pack(s)), pack(m))[1])
if MODE != "early": write_new(OUT/"unpack.c", "#include <stdlib.h>\n#include <string.h>\n#include <zlib.h>\n"
    + "".join(f"extern unsigned char {n}[]; extern const unsigned char packed_{n}[];\n" for n, *_ in packed)
    + "".join(f"extern unsigned char {n}[];\n" for n, *_ in remade)
    + """static void part(unsigned char* to, uLongf n, const unsigned char* from, uLong len)
{
	uLongf got = n;
	if (uncompress(to, &got, from, len) != Z_OK || got != n) abort();
}
static void columns(unsigned char* to, uLongf n, const unsigned char* from, uLong len, unsigned k)
{
	unsigned char* all = malloc(n);
	if (all == NULL) abort();
	part(all, n, from, len);
	const unsigned char* p = all;
	for (unsigned i = 0; i < k; i++) for (uLongf j = i; j < n; j += k) to[j] = *p++;
	free(all);
}
static void remake(unsigned char* to, uLongf n, const unsigned char* image, uLong len, uLong crc)
{
	memcpy(to, image, 8); to[0] = 'C';
	uLongf got = n - 8;
	if (compress2(to + 8, &got, image + 8, len - 8, 6) != Z_OK || got != n - 8 || crc32(0, to, n) != crc) abort();
}
__attribute__((constructor(101))) static void unpack(void)
{
"""
    + "".join(f"\tpart({n}, {a}, packed_{n}, {b});\n" if k == 1 else f"\tcolumns({n}, {a}, packed_{n}, {b}, {k});\n" for n, a, b, k in packed)
    + "".join(f"\tremake({n}, {sizes[n]}, {i}, {sizes[i]}, {crc}u);\n" for n, i, crc in remade)
    + "}\n")
if MOVIES: rt["movie_data"] = md
if MODE != "early": rt["unpack"] = OUT/"unpack.c"
game = sorted((B/"RecompiledABC").glob("*.c")) + sorted((B/"RecompiledScripts").glob("*.c"))
game += [f for f in sorted((B/"RecompiledTags").glob("*.c")) if f.name != "draws.c"] + [TAB/"draws.c", bt]
game = {f.stem: f for f in game} if MODE != "early" else {}   # half written then

# The timeline files spell out whole movies and sounds as byte lists. Those bytes are already inside the movie files
# above, so a copy of each timeline points there instead of storing them again. A list not found there stays as it is.
SHARED = {"bbr_snd_raw": GEN/"sounds.raw", "bbr_jb_image": GEN/"intro.image", "bbr_snd_image": GEN/"sounds.image"}
DEDUP = OUT/"dedup"; DEDUP.mkdir(exist_ok=True)
def share(f):
    out = DEDUP/f.name
    if out.exists() and out.stat().st_mtime > max(x.stat().st_mtime for x in (f, *SHARED.values())): return out
    blobs = {sym: p.read_bytes() for sym, p in SHARED.items()}
    def point(m):
        data = bytes(map(int, m[2].strip().rstrip(",").split(",")))
        for sym, blob in blobs.items():
            at = blob.find(data)
            if at >= 0: return f"extern const uint8_t {sym}[];\n#define {m[1]} ({sym} + {at})"
        return m[0]
    text = f.read_text(encoding="latin-1")
    out.write_text(re.sub(r"(?ms)^static const uint8_t ((?:bin|snd)_\d+_bytes)\[\] = \{(.*?)^\};", point, text), encoding="latin-1", newline="\n")
    return out
for files in (rt, game):
    for k in files:
        if k.endswith("abc_timeline"): files[k] = share(files[k])
step("packing the data")

# Most of the time for a small file goes to reading the same headers again, so small ones are compiled many at a time.
# A file with our own changes stays alone: two of those can hold a helper with the same name.
UNITY = OUT/"unity"; UNITY.mkdir(exist_ok=True)
def together(kind, most):
    group, size, n = [], 0, 0
    def close():
        nonlocal group, size, n
        if len(group) > 1:
            f = UNITY/f"abc_{kind}_g{n}.c"; n += 1
            write_new(f, "".join(f'#include "{x.as_posix()}"\n' for x in group))
            for x in group: del game[x.stem]
            game[f.stem] = f
        group, size = [], 0
    for x in sorted((f for k, f in game.items() if re.fullmatch(rf"abc\d+_{kind}", k)), key=lambda f: f.name):
        b = x.stat().st_size
        if b > most // 2 or b"bbr" in x.read_bytes(): continue
        if size + b > most: close()
        group.append(x); size += b
    close()
together("tables", 400_000); together("methods", 300_000)

ix = OUT/"inc"; (ix/"memory").mkdir(parents=True, exist_ok=True)
shutil.copy2(RT/"src/avm2/avm2_bitmap.c", ix/"avm2_bitmap_kernels.inc")
shutil.copy2(RT/"src/actionmodern/unicode_case_tables.h", ix); shutil.copy2(RT/"include/memory/heap.h", ix/"memory")
INC = [PORT/"compat", ix, B/"RecompiledABC", B/"RecompiledScripts", B/"RecompiledTags", RT/"include"]
INC += [RT/"include"/d for d in ("actionmodern","libswf","memory","rendering","audio","avm2")]
INC += [RT/"lib/c-hashmap", RT/"lib/o1heap", RT/"lib/stb", RT/"third_party/libtess2", RT/"third_party/quickjs-libregexp",
        RT/"third_party/lzma", RT/"src/avm2", RT/"src/actionmodern", RT/"src/rendering", RT/"src/libswf", Z, SDL/"include", WG/"include"]
INC += [MOV/"intro/RecompiledABC", MOV/"sounds/RecompiledABC"]
# Needs an x86-64 processor with AVX2 and BMI2.
# -ffp-contract=off stays with it: without it a*b+c is fused into one instruction and rounds differently.
CPU = ["-march=skylake", "-ffp-contract=off"]
FLAGS = [*CPU, "-DUSE_WEBGPU", "-DHAS_CHILD_MOVIES","-DHIGH_SCAN=2", "-DSWF_AVM2", f"-DSWF_FILE_SIZE={full}", f"-DSWF_ONDISK_SIZE={swf.stat().st_size}",
         '-DSWF_URL="file:///test.swf"', "-D__USE_MINGW_SETJMP_NON_SEH", "-D_POSIX_C_SOURCE=200809L", "-D_GNU_SOURCE",
         "-include", str(PORT/"compat/win_compat.h"), "-fno-strict-aliasing", "-w", "-Werror=implicit-function-declaration", "-Werror=int-conversion"]

def changed_header(o):   # a file it includes is newer than it is (clang lists them beside the object)
    d = o.with_suffix(".d")
    if o.stem in ("big_tables", "movie_data"):
        data = TAB.glob("*.bin") if o.stem == "big_tables" else [GEN/f"{m}.{ext}" for m in ("sounds","intro") for ext in ("raw","image")]
        return any(f.stat().st_mtime > o.stat().st_mtime for f in data)
    if not d.exists(): return not o.stem.startswith("z_")
    names = re.split(r"(?<!\\)\s+", d.read_text(errors="replace").replace("\\\n", " ").split(": ", 1)[-1].strip())
    at, files = o.stat().st_mtime, (TAB/n.replace("\\ ", " ") for n in names if n)
    return any(not f.exists() or f.stat().st_mtime > at for f in files)

slow = []
def compile_one(it):
    began = time.time(); e = compile_it(it); slow.append((time.time() - began, it[0])); return e
def compile_it(it):
    stem, f = it; o = OBJ/(stem+".o")
    tmp = OBJ/(stem+".tmp.o")
    # -O1 for the big data-like files (tables, timelines: run once, slow to compile); the game's own code (_methods) gets -O2.
    opt = "-O1" if "_methods" not in stem and re.match(r"abc.*_(tables|timeline)|action$|snd_abc|jb_", stem) else "-O2"
    if f.suffix == ".S": cmd = [CC, "-c", str(f)]
    elif stem.startswith("z_"): cmd = [CC, "-O2", *CPU, "-w", "-c", str(f)]
    else: cmd = [CC, *FLAGS, *(f"-I{i}" for i in INC), opt, "-MMD", "-MF", str(o.with_suffix(".d")), "-c", str(f)]
    stamp = o.with_suffix(".flags"); how = hashlib.sha1("\n".join(cmd).encode()).hexdigest()   # a changed command rebuilds the file
    same = f.suffix == ".S" or (stamp.exists() and stamp.read_text() == how)   # .S reads no options
    if o.exists() and o.stat().st_mtime > f.stat().st_mtime and same and not changed_header(o): return None
    r = subprocess.run(cmd + ["-o", str(tmp)], env=ENV, cwd=TAB, capture_output=True, text=True, errors="replace",
                       creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    if r.returncode: return f"FAILED {f.name}\n" + "\n".join(l for l in r.stderr.splitlines() if "error" in l)[:1500]
    tmp.replace(o)
    if f.suffix != ".S": stamp.write_text(how)

todo = {**rt, **game} if MODE == "all" else dict(rt)
if MODE == "early":   # not what reads the converted game's headers, nor what patch_game.py still changes
    later = (ROOT/"tools/patch_game.py").read_text(encoding="utf-8")
    wait = re.compile(rb'\b(abc_gen|out|script_decls|constants|draws)\.h"')
    todo = {k: f for k, f in todo.items() if f.suffix != ".c" or not (wait.search(f.read_bytes()) or f"/{f.name}" in later or "libtess2" in f.parts)}
def work(it):   # a guess at how long a file takes; the longest go first, so no core waits for one at the end
    n = it[1].stat().st_size
    return n * (0.03 if it[0].endswith("timeline") else 0 if it[1].suffix == ".S" else 1 if it[0].startswith(("abc", "jb_", "snd_")) else 2)
todo = dict(sorted(todo.items(), key=work, reverse=True))
t0, bad = time.time(), 0
with ThreadPoolExecutor(JOBS) as ex:
    for i, e in enumerate(ex.map(compile_one, todo.items()), 1):
        if e: bad += 1; print(e, flush=True)
        if i % 100 == 0: print(f"{i}/{len(todo)} files, {time.time()-t0:.0f}s, {bad} failed", flush=True)
print(f"compiled {len(todo)-bad}/{len(todo)} in {time.time()-t0:.0f}s", flush=True)
if os.environ.get("BBR_TIMES"): print("slowest files:", ", ".join(f"{n} {s:.0f}" for s, n in sorted(slow, reverse=True)[:25]), flush=True)
if MODE == "early": sys.exit(0)   # what failed is tried again, and reported, by the real build
if bad: sys.exit(1)
STEP[0] = time.time()
if MODE != "runtime":
    app = OUT/"app"; app.mkdir(exist_ok=True)
    rsp = OUT/"objs.rsp"; rsp.write_text("\n".join(f'"{(OBJ/(k+".o")).as_posix()}"' for k in todo), encoding="utf-8")
    import make_icon; ico = make_icon.make()   # the first icon in the program is also the window's
    (OBJ/"icon.rc").write_text(f'1 ICON "{ico.as_posix()}"\n', encoding="utf-8")
    subprocess.run([str(LLVM/"bin/x86_64-w64-mingw32-windres.exe"), str(OBJ/"icon.rc"), "-O", "coff", "-o", str(OBJ/"icon.res.o")], env=ENV, check=True)
    t0 = time.time()
    r = subprocess.run([CC, f"@{rsp}", str(OBJ/"icon.res.o"), "-o", str(app/"BurritoBisonRevenge.exe"), "-Wl,--stack,75497472", "-Wl,--subsystem,windows", "-Wl,-S", f"-L{SDL/'lib'}", "-lSDL3",
        str(WG/"lib/libwgpu_native.dll.a"), "-lm", "-l:libwinpthread.a"], env=ENV, capture_output=True, text=True, errors="replace")
    print(r.stderr[-5000:], f"link exit {r.returncode} in {time.time()-t0:.1f}s")
    if r.returncode: sys.exit(1)
    for dll in (SDL/"bin/SDL3.dll", WG/"lib/wgpu_native.dll"):   # without their debugging names, 5 MB smaller
        subprocess.run([str(LLVM/"bin/llvm-strip.exe"), "-o", str(app/dll.name), str(dll)], env=ENV, check=True)
    step("making the program")
    import make_settings; print("settings.ini:", make_settings.make(app))   # there before the first start
    import paint_start
    if not paint_start.fresh():
        print("Painting the game's pictures ahead, so its first start is fast...", flush=True)
        if not paint_start.make(): sys.exit("Build stopped: start pictures are missing, see the ERROR above.")
    step("the start pictures")
    if (ROOT/"build/from-swf").exists():
        from from_swf import tidy; tidy()
    if (ROOT/"tools/handover.py").exists(): print("Not for the owner yet: python -I tools/handover.py ready")
