"""Build BurritoBisonRevenge-soft.exe: the same game, drawn by the processor.

Run tools/build_win.py first; this reuses its objects and swaps only the renderer.
  python -I tools/build_soft.py            compile what changed and link
  python -I tools/build_soft.py compile    only the soft renderer's own objects

The span, stroke and morph code is cut out of the generated build/win/patched/render_webgpu.c
into build/win/obj-soft, so that edges match the normal version and no runtime code is tracked.
"""
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN = ROOT / "build/win"
OBJ = WIN / "obj-soft"
SOURCE = WIN / "patched/render_webgpu.c"
EXE = WIN / "app/BurritoBisonRevenge-soft.exe"


def fail(text):
    print("ERROR build_soft: " + text)
    sys.exit(1)


def between(text, start, end, after=0):
    a = text.find(start, after)
    b = text.find(end, a + len(start)) if a >= 0 else -1
    if a < 0 or b < 0:
        fail(f"cannot find the code from '{start[:50]}' to '{end[:50]}' in render_webgpu.c")
    return text[a:b]


def function(text, head):
    m = re.search(re.escape(head) + r"[^;{]*\)[^;{]*\{.*?\n\}\n", text, re.S)
    if not m:
        fail(f"cannot find the function '{head}' in render_webgpu.c")
    return m.group(0)


def write(path, content):
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def generate():
    t = SOURCE.read_text(encoding="utf-8", errors="surrogateescape").replace("\r\n", "\n")
    tables = between(t, "#ifndef DYNAMIC_HOST\nextern u32 __attribute__((weak)) stroke_run_count;",
                     "static int hairline_flash_width = 1;") + "static int hairline_flash_width = 1;\n"
    noscale = "static int stroke_noscale_signed = 1;\n" + function(t, "static inline double stroke_noscale_axis(")
    join = between(t, "#ifdef SCAN_TABLES\n// One movie's run tables", "static void hairline_init(")
    spans = between(t, "#define LQS_PI", "static int stroke_device_affine(const WebGPURenderContext* ctx, u32 transform_id,",
                    t.find("#define LQS_PI"))
    affine = function(t, "static int stroke_device_affine(")
    widths = between(t, "static double stroke_scaled_px(", "static int lowq_scan_stroke_on(void)")
    widths = widths.rstrip()
    if widths.endswith("#if MSAA_SAMPLES == 1 || HIGH_SCAN"):
        widths = widths[:widths.rfind("#if")]
    write(OBJ / "soft_scan_gen.h",
          "\n".join([tables, noscale, join, affine, spans, widths]).encode("utf-8", "replace").decode("utf-8") + "\n")

    morph_at = t.find("typedef struct { const u32 (*runs)[9]; u32 n;")
    first = between(t, "typedef struct { const u32 (*runs)[9]; u32 n;", "// A bitmap fill: the static bitmap")
    second = between(t, "static void morph_draw_gradient(", "#else\nint render_webgpu_draw_morph_paths(", morph_at)
    write(OBJ / "soft_morph_gen_a.h", first.encode("utf-8", "replace").decode("utf-8"))
    write(OBJ / "soft_morph_gen_b.h", second.encode("utf-8", "replace").decode("utf-8"))


def toolchain():
    sys.path.insert(0, str(ROOT / "tools"))
    from get_wintools import LLVM
    cc = LLVM / "bin/x86_64-w64-mingw32-clang.exe"
    if not cc.is_file():
        fail("clang not found under wintools/llvm-mingw")
    return cc


def flags():
    swf = ROOT / "build/game/game.swf"
    from from_swf import read_swf, verify
    full = struct.unpack("<I", verify(read_swf(swf), "game")[4:8])[0]
    rt = ROOT / "build/game/runtime"
    from get_wintools import ZLIB
    zlib = ZLIB if ZLIB.is_dir() else ROOT / "emsdk/upstream/emscripten/cache/ports/zlib/zlib-1.3.1"
    inc = [OBJ, ROOT / "winport/soft", ROOT / "winport/compat", WIN / "inc",
           ROOT / "build/game/RecompiledABC", ROOT / "build/game/RecompiledScripts", ROOT / "build/game/RecompiledTags",
           rt / "include"]
    inc += [rt / "include" / n for n in ("actionmodern", "libswf", "memory", "rendering", "audio", "avm2")]
    inc += [rt / "lib" / n for n in ("c-hashmap", "o1heap", "stb")]
    inc += [rt / "third_party" / n for n in ("libtess2", "quickjs-libregexp", "lzma")]
    inc += [rt / "src" / n for n in ("avm2", "actionmodern", "rendering", "libswf")]
    inc += [zlib, ROOT / "wintools/sdl3/SDL3-3.4.22/x86_64-w64-mingw32/include", ROOT / "wintools/wgpu/include"]
    out = ["-march=skylake", "-ffp-contract=off", "-O2", "-DUSE_WEBGPU", "-DHAS_CHILD_MOVIES", "-DHIGH_SCAN=2",
           "-DSWF_AVM2", f"-DSWF_FILE_SIZE={full}", f"-DSWF_ONDISK_SIZE={swf.stat().st_size}",
           '-DSWF_URL="file:///test.swf"', "-D__USE_MINGW_SETJMP_NON_SEH", "-D_POSIX_C_SOURCE=200809L",
           "-D_GNU_SOURCE", "-include", str(ROOT / "winport/compat/win_compat.h"), "-fno-strict-aliasing", "-w",
           "-Werror=implicit-function-declaration", "-Werror=int-conversion"]
    for d in inc:
        out += ["-I", str(d)]
    return out


def main():
    if not SOURCE.exists():
        fail("run tools/build_win.py first (no patched renderer)")
    OBJ.mkdir(parents=True, exist_ok=True)
    generate()
    cc = toolchain()
    from get_wintools import compiler_env
    env = compiler_env()
    low = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    cwd = ROOT / "build/tables-orig"
    cwd = cwd if cwd.exists() else ROOT

    objs = []
    for src in sorted((ROOT / "winport/soft").glob("*.c")):
        obj = OBJ / (src.stem + ".o")
        r = subprocess.run([str(cc), *flags(), "-c", str(src), "-o", str(obj)], cwd=cwd, env=env, creationflags=low)
        if r.returncode:
            fail(f"{src.name} did not compile")
        objs.append(obj)
        print(f"PASS compile {src.name}")
    if sys.argv[1:] == ["compile"]:
        return

    rsp = WIN / "objs.rsp"
    if not rsp.exists():
        fail("run tools/build_win.py first (no build/win/objs.rsp)")
    listed = re.findall(r'"([^"]*)"|(\S+)', rsp.read_text(encoding="utf-8"))
    listed = [a or b for a, b in listed]
    kept = [o for o in listed if Path(o).name.lower() != "render_webgpu.o"]
    if len(kept) == len(listed):
        fail("render_webgpu.o is not in objs.rsp: the object names changed")
    soft_rsp = OBJ / "objs.rsp"
    soft_rsp.write_text("\n".join(f'"{o}"' for o in kept + [p.as_posix() for p in objs]), encoding="utf-8")
    sdl = ROOT / "wintools/sdl3/SDL3-3.4.22/x86_64-w64-mingw32"
    wg = ROOT / "wintools/wgpu"
    # -s: no symbols, the normal exe is 208 MB and the disk is nearly full.
    link = [str(cc), "@" + str(soft_rsp), "-o", str(EXE), "-s", "-Wl,--stack,75497472", f"-L{sdl / 'lib'}",
            "-lSDL3", str(wg / "lib/libwgpu_native.dll.a"), "-lm", "-l:libwinpthread.a"]
    r = subprocess.run(link, cwd=cwd, env=env, creationflags=low)
    if r.returncode:
        fail("link failed")
    print(f"PASS link {EXE} ({EXE.stat().st_size // 1000000} MB)")


main()
