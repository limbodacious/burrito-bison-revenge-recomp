"""Builds and test runs one after another, with one question on the screen for all of them. Stops at the first OpenGL freeze.
usage: python -I -X utf8 tools/queue_runs.py <minutes in all> "build <name> [--base ...]" "play <minutes> <way> [<way> ...]" ...
<way> as for hunt.py; in it, TRY/<name>@ stands for exe=build/win/try/<name>/app."""
import subprocess, sys, time
import pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import guard
PY = [sys.executable, "-I", "-X", "utf8"]; T = guard.ROOT/"tools"
end = time.time() + 1500   # a job that is already running may finish first
while guard.running("BurritoBisonRevenge.exe") and time.time() < end: time.sleep(3)
time.sleep(20)   # the job that ran it needs a moment to finish
guard.heavy("a row of tests", 1.0)
jobs, asked = sys.argv[2:], False
for j in jobs:
    kind, *a = j.split()
    if kind == "build":
        r = subprocess.run([*PY, str(T/"build_try.py"), *a], cwd=guard.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((r.stdout + r.stderr)[-2500:], flush=True)
        if r.returncode: sys.exit("ERROR build: " + j)
        continue
    if not asked: guard.screen("speed and freeze tests in fullscreen", int(sys.argv[1])); asked = True
    ways = [w.replace("TRY/", "exe=build/win/try/").replace("@", "/app", 1) for w in a[1:]]
    r = subprocess.run([*PY, str(T/"hunt.py"), "--bug", "freeze", "--minutes", a[0], "--repeat", "1", "--all", *ways], cwd=guard.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = r.stdout + r.stderr; rows = [l for l in out.splitlines() if l.startswith(("PASS", "ERROR"))]
    print("\n".join(l[:330] for l in rows) or out[-1500:], flush=True)
    for l in rows:
        d = guard.BUILD/"win/hunt"/l.rsplit("; ", 1)[-1].strip()
        if d.is_dir(): print("  ", subprocess.run([*PY, str(T/"speed_log.py"), str(d)], capture_output=True, text=True).stdout.strip(), flush=True)
    if any(l.startswith("ERROR gl") for l in rows): sys.exit("STOPPED: an OpenGL run failed")
print("ALL DONE")
