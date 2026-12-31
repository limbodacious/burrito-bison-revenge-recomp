"""Does tools/patch_game.py give the same files when it runs once, twice or three times? No build, no window.
usage: python -I tools/test_patch_twice.py [COMMIT]     (COMMIT: test that commit's scripts, not the ones here)
Clean input: a temp copy of build/game's files with every known change taken out again, held against the hashes of the
converter's own output (build/orig-hashes.json) and of the runtime (tools/runtime.sha256).
A step that changes the output on purpose: commit it, then set BASE to that commit."""
import contextlib, hashlib, io, json, pathlib, subprocess, sys, tempfile
R = pathlib.Path(__file__).resolve().parent.parent; GAME = R/"build/game"
BASE = "7b8f4d0"   # its single run is the answer key
SCRIPTS = ("patch_game.py", "patch_bake.py", "patch_shop.py", "patch_wide_game.py", "tess_cache.inc")
MUTE = "RecompiledABC/abc12_methods.c"; TESS = "runtime/third_party/libtess2/tess.h"
bad = 0
def say(name, why=""):
    global bad; bad += bool(why)
    print(f"ERROR {name}: {why}" if why else f"PASS {name}", flush=True)

def scripts_of(commit, to):
    to.mkdir()
    for n in SCRIPTS:
        (to/n).write_bytes(subprocess.run(["git", "-C", str(R), "show", f"{commit}:tools/{n}"], capture_output=True, check=True).stdout)
    return to

def back(name, s, old, new, times=1):   # one change taken out again
    assert s.count(new) == times, f"{name}: {s.count(new)} of {new[:60]!r}, wanted {times}"
    return s.replace(new, old)

def clean(old, tree):
    """The files patch_game.py touches, as they were before it."""
    text, steps = {}, []
    def load(rel):
        if rel in text: return
        text[rel] = (GAME/rel).read_text(encoding="utf-8")
        (tree/rel).parent.mkdir(parents=True, exist_ok=True); (tree/rel).write_text(text[rel], encoding="utf-8", newline="\n")
    def note(rel, pairs, tag): load(rel); steps.append((rel, pairs, tag))
    sys.path.insert(0, str(old)); import patch_shop as shop
    for rel in (*shop.FILES, MUTE, TESS): load(rel)
    # The old script itself says what its steps are: it runs on the copy, with a patch() that only notes them down.
    src = (old/"patch_game.py").read_text(encoding="utf-8"); first = "GET = '''"
    assert src.count(first) == 1, "no place for the note-taking patch()"
    argv = sys.argv; sys.argv = ["patch_game.py", str(tree), "--silent"]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(src.replace(first, "patch = note\n" + first), "patch_game.py", "exec"), {"__file__": str(old/"patch_game.py"), "note": note})
    finally: sys.argv = argv
    # A file that is patched twice today loses the second helping first.
    twice = [st for st in steps if st[0].endswith("abc95_methods.c") and st[2] == "BBR-BAKE" and "BBR-LAP" in text[st[0]]]
    for rel, pairs, tag in twice + steps[::-1]:
        if tag in text[rel]:
            for a, b in reversed(pairs): text[rel] = back(rel, text[rel], a, b)
    shop.swap = back   # the shop's changes, the other way round
    head = '#include "abc_gen.h"\n'
    def unshop(name, s): return shop.FILES[name](name, back(name, s, head, head + shop.FLAG))
    return {rel: (unshop(rel, s) if "BBR-SHOP" in s else s).encode("utf-8") for rel, s in text.items()}

def put(tree, files):
    for rel, b in files.items(): (tree/rel).write_bytes(b)
def get(tree): return {f.relative_to(tree).as_posix(): f.read_bytes() for f in tree.rglob("*") if f.is_file()}
def run(scripts, tree, *more):
    r = subprocess.run([sys.executable, "-I", "-B", str(scripts/"patch_game.py"), str(tree), *more], capture_output=True, text=True, errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()
def ran(scripts, tree, *more):
    code, said = run(scripts, tree, *more)
    assert code == 0, "patch_game.py stopped: " + (said.splitlines() or ["no word"])[-1][:300]
    return get(tree)

def main(tmp):
    old = scripts_of(BASE, tmp/"base")
    new = scripts_of(sys.argv[1], tmp/"tested") if len(sys.argv) > 1 else R/"tools"
    tree = tmp/"game"; tree.mkdir()
    start = clean(old, tree)
    known = json.loads((R/"build/orig-hashes.json").read_text())   # the first 10 digits
    known.update(l.split(maxsplit=1)[::-1] for l in (R/"tools/runtime.sha256").read_text().splitlines() if l.strip())
    wrong = [rel for rel, b in start.items() if rel not in known or not hashlib.sha256(b).hexdigest().startswith(known[rel])]
    say("clean input has the converter's own hashes", ", ".join(wrong) and "not these: " + ", ".join(wrong))
    put(tree, start); key = ran(old, tree); double = ran(old, tree)
    for more in ((), ("--silent",)):   # --silent differs in one file
        put(tree, start); runs = [ran(new, tree, *more) for _ in range(3)]
        if not more: once = runs[0]
        for rel in [MUTE] if more else sorted(once):
            off = [n for n, r in zip(("two", "three"), runs[1:]) if r[rel] != runs[0][rel]]
            idle = runs[0][rel] == start[rel] and (more or rel != MUTE)
            say(f"one run = two = three{' '.join(('', *more))}: {rel}", f"after {' and '.join(off)} it is another file" if off else "no run changed it" if idle else "")
    say("a run without --silent takes the mute out", "" if ran(new, tree)[MUTE] == once[MUTE] else "not the file of a plain run")
    off = [rel for rel in key if key[rel] != once.get(rel)]
    say(f"single run as {BASE}", ", ".join(off) and "differs: " + ", ".join(off))
    # What an older script left behind when it ran twice.
    hurt = [rel for rel in key if key[rel] != double[rel]]
    assert hurt, f"{BASE} run twice breaks nothing, so there is nothing to refuse"
    put(tree, double); code, said = run(new, tree)
    clear = all(pathlib.Path(rel).name in said for rel in hurt) and "fresh conversion" in said
    say("a file patched twice is refused", "it was accepted" if code == 0 else "" if clear else "stopped, but not saying which file and what it needs: " + said[-200:])
    say("a refusal changes nothing", "nothing was refused" if code == 0 else "" if get(tree) == double else "files were written")

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    with tempfile.TemporaryDirectory(prefix="bbr-twice-") as d:
        try: main(pathlib.Path(d))
        except Exception as e: say("the test could run to its end", f"{type(e).__name__}: {e}")
    sys.exit(bad > 0)
