"""Build FirstStart.exe, the program that turns a player's own bbr_k.swf into the game-data files (winport/convert).
Used by build_win.py, which writes game_data.h and art_tables.h first. Check: python -I tools/check_first_start.py
usage: python -I tools/build_first_start.py <folder for the program>"""
import hashlib, pathlib, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import get_wintools as deps
SRC, OUT, PORT = ROOT / "build/converter-src", ROOT / "build/win/first-start", ROOT / "winport/convert"
LEFT_OUT = {"main", "recompilation", "config", "abc_tool"}   # its command line


def make(app):
    deps.get_converter_source(SRC)
    OUT.mkdir(parents=True, exist_ok=True)
    new, obj = OUT / "source", OUT / "obj"
    obj.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-I", str(ROOT / "tools/patch_converter.py"), str(SRC), str(new)], check=True)
    zlib = deps.ZLIB if deps.ZLIB.is_dir() else ROOT / "emsdk/upstream/emscripten/cache/ports/zlib/zlib-1.3.1"
    tess, binaries, env = ROOT / "build/game/runtime/third_party/libtess2", deps.LLVM / "bin", deps.compiler_env()
    inc = [f"-I{d}" for d in (new / "include", new / "include/action", PORT, SRC / "include", SRC / "include/action", SRC / "lib/earcut/include/mapbox",
                              SRC / "lib/tomlplusplus/include", SRC / "lib/stb", zlib, tess, ROOT / "build/win/inc", ROOT / "build/win")]
    inc += ["-idirafter", str(ROOT / "build/game/runtime/include")]
    # -ffp-contract=off: a fused a*b+c rounds differently, and every byte has to match the build's own conversion
    flags = ["-O2", "-ffp-contract=off", "-fno-strict-aliasing", "-ffunction-sections", "-w", "-MD"]   # -MD: list_wintools.py reads these lists too
    cpp = [f for f in sorted((SRC / "src").rglob("*.cpp")) if f.stem not in LEFT_OUT]
    cpp = [new / f.relative_to(SRC) if (new / f.relative_to(SRC)).exists() else f for f in cpp] + [PORT / "alloc.cpp", PORT / "first_start.cpp"]
    jobs = [(f, [str(binaries / "x86_64-w64-mingw32-clang++.exe"), "-std=c++17", "-include", str(PORT / "shim.h"), *flags, *inc]) for f in cpp]
    jobs += [(f, [str(binaries / "x86_64-w64-mingw32-clang.exe"), *flags, f"-I{zlib}", f"-I{tess}"])
             for f in [*sorted(tess.glob("*.c")), *(f for f in sorted(zlib.glob("*.c")) if not f.stem.startswith("gz"))]]

    def compile_one(job):
        f, cmd = job
        o = obj / f"{f.parent.name}_{f.stem}.o"
        d, how, tmp = o.with_suffix(".d"), o.with_suffix(".flags"), o.with_suffix(".tmp.o")
        said = hashlib.sha1("\n".join(cmd).encode()).hexdigest()
        if o.exists() and d.exists() and how.exists() and how.read_text() == said:
            names = re.split(r"(?<!\\)\s+", d.read_text(errors="replace").replace("\\\n", " ").split(": ", 1)[-1].strip())
            files = [pathlib.Path(n.replace("\\ ", " ")) for n in names if n]
            if all(x.exists() and x.stat().st_mtime < o.stat().st_mtime for x in files): return o, ""
        r = subprocess.run([*cmd, "-MF", str(d), "-c", str(f), "-o", str(tmp)], env=env, capture_output=True, text=True, errors="replace",
                           creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        if r.returncode: return o, f"{f.name}\n" + "\n".join(x for x in r.stderr.splitlines() if "error" in x)[:1500]
        tmp.replace(o)
        how.write_text(said)
        return o, ""
    jobs.sort(key=lambda j: -j[0].stat().st_size)
    with ThreadPoolExecutor(2) as pool: done = list(pool.map(compile_one, jobs))
    wrong = [e for _, e in done if e]
    if wrong: sys.exit("ERROR FirstStart does not compile\n" + "\n".join(wrong)[:5000])
    subprocess.run([str(binaries / "x86_64-w64-mingw32-windres.exe"), str(PORT / "first_start.rc"), "-O", "coff", "-o", str(obj / "resources.o")], cwd=PORT, env=env, check=True)
    exe = pathlib.Path(app) / "FirstStart.exe"
    r = subprocess.run([str(binaries / "x86_64-w64-mingw32-clang++.exe"), "-static", "-municode", "-Wl,--subsystem,windows", "-Wl,--gc-sections", "-Wl,-s", "-Wl,--verbose",
                        "-Wl,--stack,8388608", *(str(o) for o, _ in done), str(obj / "resources.o"), "-lcomctl32", "-lcomdlg32", "-lgdi32", "-o", str(exe)],
                       env=env, capture_output=True, text=True, errors="replace")
    if r.returncode: sys.exit("ERROR FirstStart does not link\n" + "\n".join(x for x in r.stderr.splitlines() if "error" in x)[:3000])
    sys.path.insert(0, str(ROOT / "tools")); import no_paths; no_paths.blank(exe)   # or a player could read this PC's user name in it
    (OUT / "link.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
    return exe


if __name__ == "__main__":
    exe = make(sys.argv[1])
    print(f"PASS {exe} {exe.stat().st_size} bytes")
