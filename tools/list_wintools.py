"""List the compiler and library files a build really uses, with their hashes: tools/wintools.sha256.
get_wintools.py downloads only those. Run it after a finished build when a source file includes something new.
usage: python -I tools/list_wintools.py   (its test program stays in build/win/obj/list.exe)"""
import pathlib, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
from get_wintools import R, ZIPS, digest
head = (HERE/"build_win.py").read_text(encoding="utf-8"); head = head[:head.index("def compile_one")]
argv, sys.argv = sys.argv, ["build_win.py", "all"]
b = {"__file__": str(HERE/"build_win.py"), "__name__": "part"}; exec(head, b); sys.argv = argv
LLVM, SDL, WG, CC, OBJ = b["LLVM"], b["SDL"], b["WG"], b["CC"], b["OBJ"]


def headers(it):   # the compiler's own list of all files a source file includes
    stem, f = it
    if f.suffix == ".S": return set()
    own = [*b["CPU"]] if stem.startswith("z_") else [*b["FLAGS"], *(f"-I{i}" for i in b["INC"])]
    r = subprocess.run([CC, *own, "-O2", "-M", str(f)], env=b["ENV"], cwd=b["TAB"], capture_output=True, text=True, errors="replace")
    if r.returncode: sys.exit(f"FAILED {f.name}\n{r.stderr[-800:]}")
    names = re.split(r"(?<!\\)\s+", r.stdout.replace("\\\n", " ").split(": ", 1)[1].strip())
    return {pathlib.Path(b["TAB"]/n.replace("\\ ", " ")).resolve() for n in names if n}


with ThreadPoolExecutor(4) as pool: used = set().union(*pool.map(headers, {**b["rt"], **b["game"]}.items()))
r = subprocess.run([CC, f"@{b['OUT']/'objs.rsp'}", str(OBJ/"icon.res.o"), "-o", str(OBJ/"list.exe"), "-Wl,--verbose", "-Wl,--subsystem,windows", "-Wl,-S",
                    f"-L{SDL/'lib'}", "-lSDL3", str(WG/"lib/libwgpu_native.dll.a"), "-lm", "-l:libwinpthread.a"],
                   env=b["ENV"], capture_output=True, text=True, errors="replace")
if r.returncode: sys.exit("the link failed\n" + r.stderr[-800:])
FIRST = b["OUT"]/"first-start"   # FirstStart.exe: its last build wrote down what it read
for d in (FIRST/"obj").glob("*.d"):
    names = re.split(r"(?<!\\)\s+", d.read_text(errors="replace").replace("\\\n", " ").split(": ", 1)[1].strip())
    used |= {pathlib.Path(n.replace("\\ ", " ")).resolve() for n in names if n}
for name in re.findall(r"(?i)\b([a-z]:[\\/][^\s\"()]+\.(?:a|o|lib))\b", r.stdout + r.stderr + (FIRST/"link.txt").read_text(encoding="utf-8")):
    if pathlib.Path(name).is_file(): used.add(pathlib.Path(name).resolve())
used |= {LLVM/"bin"/n for n in (
    "x86_64-w64-mingw32-clang.exe", "x86_64-w64-mingw32-clang++.exe", "clang.exe", "clang-23.exe", "clang-target-wrapper.exe", "ld.lld.exe", "x86_64-w64-mingw32-windres.exe",
    "llvm-windres.exe", "llvm-rc.exe", "llvm-cvtres.exe", "llvm-strip.exe", "libLLVM-23.dll", "libclang-cpp.dll", "libc++.dll", "libunwind.dll",
    "libwinpthread-1.dll", "libffi-8.dll", "mingw32-common.cfg", "x86_64-w64-windows-gnu.cfg", "x86_64-pc-windows-gnu.cfg")}
used |= {SDL/"bin/SDL3.dll", WG/"lib/wgpu_native.dll", LLVM/"x86_64-w64-mingw32/share/mingw32/COPYING.MinGW-w64-runtime.txt"}   # its licence goes into the download
rows = []
for folder in ZIPS:
    top = (R/folder).resolve()
    mine = sorted(f for f in used if f.is_relative_to(top))
    rows += [f"{digest(f)} {folder} {f.relative_to(top).as_posix()}" for f in mine]
    print(f"{folder}: {len(mine)} files, {sum(f.stat().st_size for f in mine) / 1e6:.0f} MB")
(HERE/"wintools.sha256").write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
