"""Build the game as a Windows program with the compiler in wintools/.
usage: python -I tools/build_win.py [runtime|all] [--jobs N]
runtime = compile everything except the recompiled game code (finds porting errors fast); all = everything, then link.
Only files that changed (or whose compile command changed) are compiled again."""
import sys, os, re, struct, shutil, subprocess, pathlib, time, hashlib, zlib
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
B, TAB, OUT = ROOT/"build/game", ROOT/"build/tables-orig", ROOT/"build/win"
RT, OBJ, PAT, PORT = B/"runtime", OUT/"obj", OUT/"patched", ROOT/"winport"
MODE = sys.argv[1] if len(sys.argv) > 1 else "all"
JOBS = int(sys.argv[sys.argv.index("--jobs")+1]) if "--jobs" in sys.argv else 2
sys.path.insert(0, str(ROOT/"tools"))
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
subprocess.run([sys.executable, "-I", str(ROOT/"tools/gen_movies.py"), str(GEN)], check=True)
movie_c = sorted(f for m in ("sounds", "intro") for f in MOV.glob(f"{m}/RecompiledABC/*.c") if not f.stem.endswith("_registry"))
rt.update({f.stem: f for f in [*movie_c, *sorted(GEN.glob("*.c"))]})
s = (TAB/"big_tables.S").read_text()
s = re.sub(r"\.section [^\n]*", ".data", s); s = re.sub(r"\n\s*\.(type|size) [^\n]*", "", s)
# The big data goes into the program compressed and is unpacked at start, which halves the program's size.
PACK = OUT/"packed"; PACK.mkdir(parents=True, exist_ok=True); packed = []
def write_new(path, text):
    if not path.exists() or path.read_text() != text: path.write_text(text, newline="\n")
def pack(asm):
    out = []
    for sym, name in re.findall(r'(?m)^(\w+):\n\t\.incbin "([^"]+)"', asm):
        src, z = TAB/name, PACK/(sym+".z")
        if not z.exists() or z.stat().st_mtime < src.stat().st_mtime: z.write_bytes(zlib.compress(src.read_bytes(), 6))
        packed.append((sym, src.stat().st_size, z.stat().st_size))
        out.append(f'\t.bss\n\t.globl {sym}\n\t.p2align 4\n{sym}:\n\t.space {src.stat().st_size}\n'
                   f'\t.section .rdata,"dr"\n\t.globl packed_{sym}\npacked_{sym}:\n\t.incbin "{z.as_posix()}"\n')
    return "".join(out)
bt, md = OUT/"big_tables.S", OUT/"movie_data.S"
write_new(bt, pack(s)); write_new(md, pack((GEN/"movie_data.S").read_text()))
write_new(OUT/"unpack.c", "#include <stdlib.h>\n#include <zlib.h>\n"
    + "".join(f"extern unsigned char {n}[]; extern const unsigned char packed_{n}[];\n" for n, _, _ in packed)
    + "__attribute__((constructor(101))) static void unpack(void)\n{\n"
    + "".join(f"\t{{ uLongf n = {a}; if (uncompress({n}, &n, packed_{n}, {b}) != Z_OK || n != {a}) abort(); }}\n" for n, a, b in packed)
    + "}\n")
rt["movie_data"] = md; rt["unpack"] = OUT/"unpack.c"
game = sorted((B/"RecompiledABC").glob("*.c")) + sorted((B/"RecompiledScripts").glob("*.c"))
game += [f for f in sorted((B/"RecompiledTags").glob("*.c")) if f.name != "draws.c"] + [TAB/"draws.c", bt]
game = {f.stem: f for f in game}

ix = OUT/"inc"; (ix/"memory").mkdir(parents=True, exist_ok=True)
shutil.copy2(RT/"src/avm2/avm2_bitmap.c", ix/"avm2_bitmap_kernels.inc")
shutil.copy2(RT/"src/actionmodern/unicode_case_tables.h", ix); shutil.copy2(RT/"include/memory/heap.h", ix/"memory")
INC = [PORT/"compat", ix, B/"RecompiledABC", B/"RecompiledScripts", B/"RecompiledTags", RT/"include"]
INC += [RT/"include"/d for d in ("actionmodern","libswf","memory","rendering","audio","avm2")]
INC += [RT/"lib/c-hashmap", RT/"lib/o1heap", RT/"lib/stb", RT/"third_party/libtess2", RT/"third_party/quickjs-libregexp",
        RT/"third_party/lzma", RT/"src/avm2", RT/"src/actionmodern", RT/"src/rendering", RT/"src/libswf", Z, SDL/"include", WG/"include"]
INC += sorted({f.parent for f in movie_c})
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

def compile_one(it):
    stem, f = it; o = OBJ/(stem+".o")
    tmp = OBJ/(stem+".tmp.o")
    # -O1 for the big data-like files (tables, timelines: run once, slow to compile); the game's own code (_methods) gets -O2.
    opt = "-O1" if "_methods" not in stem and re.match(r"abc.*_(tables|timeline)|abc_timeline|action$|snd_abc|jb_", stem) else "-O2"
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

todo = dict(rt) if MODE == "runtime" else {**rt, **game}
t0, bad = time.time(), 0
with ThreadPoolExecutor(JOBS) as ex:
    for i, e in enumerate(ex.map(compile_one, todo.items()), 1):
        if e: bad += 1; print(e, flush=True)
        if i % 100 == 0: print(f"{i}/{len(todo)} files, {time.time()-t0:.0f}s, {bad} failed", flush=True)
print(f"compiled {len(todo)-bad}/{len(todo)} in {time.time()-t0:.0f}s", flush=True)
if bad: sys.exit(1)
if MODE != "runtime":
    app = OUT/"app"; app.mkdir(exist_ok=True)
    rsp = OUT/"objs.rsp"; rsp.write_text("\n".join(f'"{(OBJ/(k+".o")).as_posix()}"' for k in todo), encoding="utf-8")
    t0 = time.time()
    r = subprocess.run([CC, f"@{rsp}", "-o", str(app/"BurritoBisonRevenge.exe"), "-Wl,--stack,75497472", f"-L{SDL/'lib'}", "-lSDL3",
        str(WG/"lib/libwgpu_native.dll.a"), "-lm", "-l:libwinpthread.a"], env=ENV, capture_output=True, text=True, errors="replace")
    print(r.stderr[-5000:], f"link exit {r.returncode} in {time.time()-t0:.1f}s")
    if r.returncode: sys.exit(1)
    shutil.copy2(SDL/"bin/SDL3.dll", app); shutil.copy2(WG/"lib/wgpu_native.dll", app)
    if (ROOT/"build/from-swf").exists():
        from from_swf import tidy; tidy()
