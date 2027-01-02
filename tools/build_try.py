"""Build a try-out beside the real game in about a minute: build/win/try/<name>. The game's own build is not touched.
usage: python -I tools/build_try.py <name> [--base patch_draw,patch_keep]
--base = take those patch files from build/win/lunch/base (as they were before the speed work) instead of tools/."""
import importlib.util, pathlib, re, runpy, subprocess, sys, time
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); import guard
ROOT = guard.ROOT; WIN = ROOT/"build/win"; NAME = sys.argv[1]; T = WIN/"try"/NAME; SRC, OBJ = T/"src", T/"obj"
BASE = sys.argv[3].split(",") if sys.argv[2:3] == ["--base"] else []
if __name__ == "__main__" and sys.argv[1] == "--patch":   # inside: patch_win.py with some of its helpers swapped
    out, names = sys.argv[2], [n for n in sys.argv[3].split(",") if n]
    for n in names:
        spec = importlib.util.spec_from_file_location(n, WIN/"lunch/base"/(n + ".py")); m = importlib.util.module_from_spec(spec)
        m.__file__ = str(HERE/(n + ".py")); sys.modules[n] = m; spec.loader.exec_module(m); m.__file__ = str(HERE/(n + ".py"))
    sys.argv = ["patch_win.py", str(ROOT/"build/game"), out]; runpy.run_path(str(HERE/"patch_win.py"), run_name="__main__"); sys.exit()
guard.heavy("a try-out build", 1.0)
t0 = time.time(); SRC.mkdir(parents=True, exist_ok=True); OBJ.mkdir(exist_ok=True); (T/"app").mkdir(exist_ok=True)
subprocess.run([sys.executable, "-I", __file__, "--patch", str(SRC), ",".join(BASE)], check=True)
head = (HERE/"build_win.py").read_text(encoding="utf-8"); head = head[:head.index("todo = dict(rt)")]
cut = 'subprocess.run([sys.executable, "-I", str(ROOT/"tools/patch_win.py"), str(B), str(PAT)], check=True)\n'; assert head.count(cut) == 1
argv, sys.argv = sys.argv, ["build_win.py", "all"]; b = {"__file__": str(HERE/"build_win.py"), "__name__": "part"}; exec(head.replace(cut, ""), b); sys.argv = argv
# what differs from the real build: patched files with other text, and Windows files newer than their object
objs, todo = (WIN/"objs.rsp").read_text(), []
for f in sorted(SRC.glob("*.c")):
    was = WIN/"patched"/f.name
    if not was.exists() or was.read_bytes() != f.read_bytes(): todo.append(f)
for f in sorted((ROOT/"winport").glob("*.c")):
    o = WIN/"obj"/(f.stem + ".o")
    if not o.exists() or o.stat().st_mtime < f.stat().st_mtime: todo.append(f)
print("compiling", " ".join(f.name for f in todo), flush=True)
def one(f):
    o = OBJ/(f.stem + ".o")
    if o.exists() and o.stat().st_mtime > f.stat().st_mtime: return None
    r = subprocess.run([str(c) for c in [b["CC"], *b["FLAGS"], *(f"-I{i}" for i in b["INC"]), "-O2", "-c", f, "-o", o]], env=b["ENV"], cwd=b["TAB"], capture_output=True, text=True, errors="replace")
    return f"FAILED {f.name}\n" + "\n".join(l for l in r.stderr.splitlines() if "error" in l)[:2000] if r.returncode else None
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(2) as ex: bad = [e for e in ex.map(one, todo) if e]
if bad: sys.exit("\n".join(bad))
for f in todo:
    a = f'"{(b["OBJ"]/(f.stem + ".o")).as_posix()}"'; n = f'"{(OBJ/(f.stem + ".o")).as_posix()}"'
    objs = objs.replace(a, n) if a in objs else objs + "\n" + n
import make_icon; (OBJ/"icon.rc").write_text(f'1 ICON "{make_icon.make().as_posix()}"\n', encoding="utf-8")
def run(*c):
    r = subprocess.run([str(x) for x in c], env=b["ENV"], capture_output=True, text=True, errors="replace")
    if r.returncode: sys.exit("FAILED\n" + r.stderr[-2500:])
run(b["LLVM"]/"bin/x86_64-w64-mingw32-windres.exe", OBJ/"icon.rc", "-O", "coff", "-o", OBJ/"icon.res.o")
(OBJ/"objs.rsp").write_text(objs + f'\n"{(OBJ/"icon.res.o").as_posix()}"')
run(b["CC"], f'@{OBJ/"objs.rsp"}', "-o", T/"app/BurritoBisonRevenge.exe", "-Wl,--stack,75497472", "-Wl,--subsystem,windows", "-Wl,-S", f"-L{b['SDL']/'lib'}", "-lSDL3", b["WG"]/"lib/libwgpu_native.dll.a", "-lm", "-l:libwinpthread.a")
import shutil
for f in (WIN/"app/SDL3.dll", WIN/"app/wgpu_native.dll", WIN/"lunch/app/settings.ini"): shutil.copy2(f, T/"app")
import game_data; game_data.share(WIN/"app", T/"app")
print(f"PASS built {T/'app'} in {time.time() - t0:.0f} s")
