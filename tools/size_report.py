"""What fills the Windows program and its folder. Reads files only, opens no window.
usage: python -I tools/size_report.py [program.exe] [--top N]"""
import re, sys, struct, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
WIN = ROOT/"build/win"
args = sys.argv[1:]
TOP = int(args.pop(args.index("--top")+1)) if "--top" in args else 15
if "--top" in args: args.remove("--top")
EXE = pathlib.Path(args[0]) if args else WIN/"app/BurritoBisonRevenge.exe"
MB = 1e6

def coff(data, at=0):
    """(sections [(name, virtual size, bytes in file, address, relocations)], symbol table offset, count) of an object or program"""
    if data[at:at+4] == b"\0\0\xff\xff":   # a big object
        n, sp, ns = struct.unpack_from("<III", data, at+44); head, size = at+56, 20
    else:
        _, n, _, sp, ns, opt, _ = struct.unpack_from("<HHIIIHH", data, at); head, size = at+20+opt, 18
    strings = sp + ns*size
    out = []
    for i in range(n):
        name, vs, va, rs, rp, rel, _, nrel, _, ch = struct.unpack_from("<8sIIIIIIHHI", data, head+40*i)
        name = name.rstrip(b"\0").decode("latin-1")
        if name.startswith("/"): name = cstr(data, strings + int(name[1:]))
        out.append((name, vs, 0 if ch & 0x80 else rs, va, nrel))
    return out, sp, ns, size

def cstr(data, at): return data[at:data.index(b"\0", at)].decode("latin-1")

def kind(name):
    for k in (".text", ".rdata", ".data", ".bss", ".pdata", ".xdata", ".debug", ".reloc"):
        if name.startswith(k): return k
    return "other"

def group(stem):
    if stem in ("big_tables", "movie_data"): return "packed data (tables, extra movies)"
    if stem.startswith("z_"): return "zlib"
    if stem.startswith("jb_") or stem.startswith("snd_"): return "extra movies' code and pictures"
    if stem == "draws": return "game drawing tables"
    if re.match(r"abc.*timeline", stem): return "game timelines"
    if re.match(r"abc.*_tables", stem): return "game class tables"
    if re.match(r"abc\d+_methods", stem): return "game methods"
    if stem in ("action", "tagMain") or stem.startswith(("abc", "script", "tag_", "constants")): return "game other (tags, registry, actions)"
    if (ROOT/"winport"/(stem+".c")).exists(): return "Windows port code"
    return "runtime"

def main():
    print(f"== folder {EXE.parent}")
    for f in sorted(EXE.parent.glob("*"), key=lambda f: -f.stat().st_size if f.is_file() else 0):
        if f.is_file(): print(f"{f.stat().st_size/MB:9.2f} MB  {f.name}")
    print(f"{sum(f.stat().st_size for f in EXE.parent.rglob('*') if f.is_file())/MB:9.2f} MB  total, saves included")

    data = EXE.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3c)[0] + 4
    secs, sp, ns, sz = coff(data, pe)
    print(f"\n== {EXE.name}: {len(data)/MB:.2f} MB by section (bytes in the file)")
    debug = 0
    for name, vs, rs, va, _ in secs:
        if name.startswith(".debug"): debug += rs
        else: print(f"{rs/MB:9.2f} MB  {name}   ({vs/MB:.2f} MB in memory)")
    print(f"{debug/MB:9.2f} MB  .debug_* (from the toolchain's own libraries)")
    strlen = struct.unpack_from("<I", data, sp+ns*sz)[0] if sp else 0
    print(f"{ns*sz/MB:9.2f} MB  symbol table ({ns} entries)\n{strlen/MB:9.2f} MB  symbol names   (win_crash.c reads both to name the places in a crash report)")

    sizes, stored = {}, {}
    for s in ("big_tables.S", "movie_data.S"):
        if (WIN/s).exists():
            text = (WIN/s).read_text()
            sizes.update((n, int(a)) for n, a in re.findall(r"(?m)^(\w+):\n\t\.space (\d+)", text))
            stored.update(re.findall(r'(?m)^packed_(\w+):\n\t\.incbin "([^"]+)"', text))
    print("\n== packed data (unpacked at start)")
    total = 0
    for name, raw in sizes.items():
        z = pathlib.Path(stored.get(name, "")); n = z.stat().st_size if name in stored and z.exists() else 0; total += n
        print(f"{n/MB:9.2f} MB  {name:16} to {raw/MB:7.2f} MB" + ("" if name in stored else "   (made at start)"))
    print(f"{total/MB:9.2f} MB  together")

    rsp = WIN/"objs.rsp"
    if not rsp.exists(): return
    groups, objs, missing = collections.defaultdict(collections.Counter), {}, 0
    for path in re.findall(r'"([^"]+)"', rsp.read_text(encoding="utf-8")):
        p = pathlib.Path(path)
        if not p.exists(): missing += 1; continue
        c = collections.Counter()
        for name, vs, rs, va, _ in coff(p.read_bytes())[0]: c[kind(name)] += rs
        groups[group(p.stem)] += c; objs[p.stem] = c
    cols = (".text", ".rdata", ".data", ".pdata", ".xdata")
    print("\n== linked object files by group, MB" + (f" ({missing} missing)" if missing else "")
          + "   (objects, not the program: identical strings are merged at linking)")
    print(f"{'':40}" + "".join(f"{c:>8}" for c in cols) + "     all")
    for g, c in sorted(groups.items(), key=lambda g: -sum(g[1][k] for k in cols)):
        print(f"{g:40}" + "".join(f"{c[k]/MB:8.2f}" for k in cols) + f"{sum(c[k] for k in cols)/MB:8.2f}")
    print(f"\n== largest {TOP} objects, MB")
    for k, c in sorted(objs.items(), key=lambda o: -sum(o[1][k] for k in cols))[:TOP]:
        print(f"{sum(c[x] for x in cols)/MB:9.2f}  {k:28}" + "  ".join(f"{x} {c[x]/MB:.2f}" for x in cols[:3] if c[x]))

    # a symbol's size is the distance to the next one in its section
    strings = sp+ns*sz; at = collections.defaultdict(list); i = 0
    while i < ns:
        e = data[sp+i*sz:sp+(i+1)*sz]
        val, sec, typ, cls, aux = struct.unpack_from("<IhHBB", e, 8)
        if sec > 0 and cls in (2, 3):
            name = cstr(data, strings+struct.unpack_from("<I", e, 4)[0]) if e[:4] == b"\0\0\0\0" else e[:8].rstrip(b"\0").decode("latin-1")
            if not name.startswith("."): at[sec].append((val, name))
        i += 1 + aux
    big = []
    for sec, l in at.items():
        name, vs, rs = secs[sec-1][:3]
        if name not in (".text", ".rdata", ".data"): continue
        l.sort()
        for (v, n), (w, _) in zip(l, l[1:] + [(rs, "")]):
            if v < rs: big.append((min(w, rs)-v, name, n))
    print(f"\n== largest {TOP*2} things in the program, MB in the file")
    for s, sec, n in sorted(big, reverse=True)[:TOP*2]: print(f"{s/MB:9.2f}  {sec:7} {n}")
main()
