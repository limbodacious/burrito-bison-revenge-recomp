"""Build a recompiled bundle with the emsdk in this folder (what the bundle's build.sh does, two files at a time).
usage: python -I build.py BUNDLE_DIR TABLES_DIR [compile|link|all]
Skips objects that already exist; a failed file is listed and the rest go on."""
import sys, os, subprocess, pathlib, re, struct, shutil, time
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
B, TAB = (pathlib.Path(a).resolve() for a in sys.argv[1:3])
MODE = sys.argv[3] if len(sys.argv) > 3 else "all"
RT, OUT = B / "runtime", B / "out"
OBJ = OUT / "obj"; OBJ.mkdir(parents=True, exist_ok=True)
EMDIR = ROOT / "emsdk/upstream/emscripten"
EMCC = [sys.executable, str(EMDIR / "emcc.py")]
ENV = dict(os.environ, EM_CONFIG=str(ROOT / "emsdk/.emscripten"), EMCC_CORES="2")
NAME = (B / "NAME").read_text().strip()
if not re.fullmatch(r"[a-zA-Z0-9_-]+", NAME): sys.exit("Invalid bundle name")

sh = (B / "build.sh").read_text()
rt_c = re.search(r"RUNTIME_C=\((.*?)\)", sh, re.S)[1].split()
src = [RT / "main.c"] + [RT / "src" / f for f in rt_c]
src += [RT / "lib/c-hashmap/map.c", RT / "lib/o1heap/o1heap.c"]
for d in ("third_party/libtess2", "src/avm2", "third_party/quickjs-libregexp", "third_party/lzma"):
    src += sorted((RT / d).glob("*.c"))
src += sorted((B / "RecompiledABC").glob("*.c")) + sorted((B / "RecompiledScripts").glob("*.c"))
src += [f for f in sorted((B / "RecompiledTags").glob("*.c")) if f.name != "draws.c"]
src += [TAB / "draws.c", TAB / "big_tables.S"]
src = list({f.stem: f for f in src}.values())   # build.sh stages by name, the later one wins

inc_extra = OUT / "inc"; (inc_extra / "memory").mkdir(parents=True, exist_ok=True)
shutil.copy(RT / "src/avm2/avm2_bitmap.c", inc_extra / "avm2_bitmap_kernels.inc")
shutil.copy(RT / "src/actionmodern/unicode_case_tables.h", inc_extra)
shutil.copy(RT / "include/memory/heap.h", inc_extra / "memory")
INC = [inc_extra, B/"RecompiledABC", B/"RecompiledScripts", B/"RecompiledTags", RT/"include"]
INC += [RT/"include"/d for d in ("actionmodern","libswf","memory","rendering","audio","avm2")]
INC += [RT/"lib/c-hashmap", RT/"lib/o1heap", RT/"lib/stb", RT/"third_party/libtess2",
        RT/"third_party/quickjs-libregexp", RT/"third_party/lzma", RT/"src/avm2", RT/"src/actionmodern"]
swf = B / f"{NAME}.swf"
full = struct.unpack("<I", swf.read_bytes()[4:8])[0]
DEF = ["-DUSE_WEBGPU", "-DHIGH_SCAN=2", "-DSWF_AVM2", "-DMOCK_DATE_TIME=981152406000LL",
       f"-DSWF_FILE_SIZE={full}", f"-DSWF_ONDISK_SIZE={swf.stat().st_size}", '-DSWF_URL="file:///test.swf"']
WARN = ["-Wno-error=implicit-function-declaration", "-Wno-implicit-function-declaration",
        "-Wno-unused-variable", "-Wno-unused-but-set-variable", "-Wno-incompatible-pointer-types"]

def compile_one(f):
    o = OBJ / (f.stem + ".o")
    if o.exists(): return None
    tmp = OBJ / (f.stem + ".tmp.o")
    if f.suffix == ".S":
        cmd = EMCC + ["-c", str(f), "-o", str(tmp)]
    else:
        opt = "-O1" if re.match(r"abc.*_(methods|tables|timeline)|abc_timeline", f.stem) else "-O2"
        cmd = EMCC + DEF + ["-msimd128", "--use-port=emdawnwebgpu", "-sUSE_ZLIB=1"] + [f"-I{i}" for i in INC] + WARN + \
              [opt, "-fno-strict-aliasing", "-c", str(f), "-o", str(tmp)]
    r = subprocess.run(cmd, env=ENV, cwd=TAB, capture_output=True, text=True, errors="replace")
    if r.returncode: return f"FAILED {f.name}\n{r.stderr[-1500:]}"
    tmp.replace(o)

def compile_all():
    first = [f for f in src if f.name in ("avm2_bitmap.c", "big_tables.S")]
    t0, bad = time.time(), []
    for f in first:                      # these alone first: they fetch the zlib and WebGPU ports once
        e = compile_one(f)
        if e: print(e, flush=True); sys.exit(1)
    with ThreadPoolExecutor(2) as ex:
        for i, e in enumerate(ex.map(compile_one, src), 1):
            if e: bad.append(e); print(e, flush=True)
            if i % 50 == 0: print(f"{i}/{len(src)} files, {time.time()-t0:.0f}s, {len(bad)} failed", flush=True)
    print(f"compiled {len(src)-len(bad)}/{len(src)} in {time.time()-t0:.0f}s", flush=True)
    if bad: sys.exit(1)

def link():
    rsp = OUT / "objs.rsp"
    rsp.write_text("\n".join(f'"{(OBJ/(f.stem+".o")).as_posix()}"' for f in src))
    exp = '["_main","_runSWF","_audio_fill_buffer","_avm2_ei_dispatch","_avm2_so_flush_all","_avm2_so_reload","_malloc","_free"]'
    cmd = EMCC + [f"@{rsp}", "--use-port=emdawnwebgpu", "-msimd128", "--pre-js", str(RT/"edge_switch.js"),
        "-Wl,--fatal-warnings", "-o", str(OUT / f"{NAME}.js"), "-sWASM=1", f"-sEXPORTED_FUNCTIONS={exp}",
        '-sEXPORTED_RUNTIME_METHODS=["ccall","cwrap","HEAPF32","HEAPU8"]', "-sALLOW_MEMORY_GROWTH=1",
        "-sINITIAL_MEMORY=256MB", "-sSTACK_SIZE=8MB", "-sASYNCIFY", "-sASYNCIFY_STACK_SIZE=65536",
        "-sUSE_ZLIB=1", "-sMAXIMUM_MEMORY=4GB", "--profiling-funcs", "-O2"]
    t0 = time.time(); r = subprocess.run(cmd, env=ENV, capture_output=True, text=True, errors="replace")
    print((r.stdout + r.stderr)[-4000:], f"link exit {r.returncode} in {time.time()-t0:.0f}s", flush=True)
    if r.returncode: sys.exit(1)
    c = (B / "RecompiledTags/constants.h").read_text()
    w, h = (re.search(rf"#define FRAME_{k} (\d+)", c)[1] for k in ("WIDTH", "HEIGHT"))
    t = (RT / "index_template_graphics.html").read_text(encoding="utf-8").replace("{{TEST_NAME}}", NAME)
    t = t.replace('<canvas id="canvas" width="550" height="400">', f'<canvas id="canvas" width="{w}" height="{h}">')
    (OUT / "index.html").write_text(t, encoding="utf-8")
    if (RT / "swf_bridge.js").exists(): shutil.copy(RT / "swf_bridge.js", OUT)

if MODE in ("compile", "all"): compile_all()
if MODE in ("link", "all"): link()
