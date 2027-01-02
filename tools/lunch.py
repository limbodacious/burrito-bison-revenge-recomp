"""One unattended test session for the freeze: plays the detector build (tools/make_trace.py) with the background on and off
in turns, with the old build now and then, then replays the recorded freeze. Starts nothing that can't end by minute 75.
Results: build/win/lunch/RESULTS.md.
usage: python -I tools/lunch.py [--dry]     (--dry prints every command and changes nothing)"""
import csv, ctypes, os, pathlib, re, shutil, subprocess, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import guard
ROOT, WIN = guard.ROOT, guard.BUILD/"win"
OUT = WIN/"lunch"; APP = OUT/"app"; WATCH = OUT/f"watch-{time.strftime('%m%d-%H%M%S')}"; DRY = sys.argv[1:] == ["--dry"]
MINE = [WIN/"app/settings.ini", WIN/"app/save", WIN/"my-save-2026-12-30-1135"]   # his: must be the same at the end
NEW = "exe=build/win/lunch/trace,BBR_CRUMB=1,BBR_VSYNC=0"
WAYS = {"bg-on": NEW, "bg-off": NEW + ",BBR_NOBG=1", "shop-only": "mode=shop," + NEW, "control": "exe=build/win/app-control"}
# on and off take turns, and which goes first turns round, so a warm PC doesn't always hit the same way
ROUND = [("bg-on", 4), ("bg-off", 4), ("bg-off", 4), ("bg-on", 4)]
PLAN = ROUND + [("shop-only", 3), ("control", 4)] + ROUND + [("shop-only", 3)] + ROUND
T0 = time.time(); END = T0 + 75*60; KEEP = 5*60   # the recording always gets the last 5 minutes
rows, notes, steps, before = [], [], [], {}
def left(): return END - time.time()

def marks():
    files = [f for p in MINE for f in ([p] if p.is_file() else sorted(p.iterdir())) if f.is_file()]
    return {str(f.relative_to(WIN)): guard.digest(f) for f in files}

def call(cmd, limit, env=None):
    env = env or {}
    print(f"{time.strftime('%H:%M:%S')} {' '.join(f'{k}={v}' for k, v in env.items())} python -I {' '.join(cmd)}  (at most {limit/60:.0f} min)", flush=True)
    if DRY: return 0, ""
    log = OUT/"commands.log"
    with open(log, "ab") as f:
        f.write(f"\n{time.strftime('%H:%M:%S')} {cmd}\n".encode()); f.flush(); start = f.tell()
        p = subprocess.Popen([sys.executable, "-I", "-X", "utf8", *cmd], cwd=ROOT, env={**os.environ, **env}, stdin=subprocess.DEVNULL, stdout=f, stderr=f)
        try: code = p.wait(limit)
        except subprocess.TimeoutExpired:   # only this command and what it started
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); p.wait(); code = "stopped, it took too long"
    with open(log, "rb") as f: f.seek(start); return code, f.read().decode("utf-8", "replace")

def seen(since):   # what the watcher wrote since then
    data, hangs, h = [], [], WATCH/"hangs.txt"
    for f in sorted(WATCH.glob("*.csv")):
        if f.stat().st_mtime < since: continue
        with open(f, newline="") as s: data += list(csv.DictReader(s))
    if h.exists(): hangs = [l for l in h.read_text().splitlines() if l[:8] >= time.strftime("%H:%M:%S", time.localtime(since))]
    return data, hangs
def num(data, col): return [float(r[col]) for r in data if r.get(col)]
def mb(v): return f"{v[0]:.0f} to {max(v):.0f}" if v else "missing"

def slow(log):   # the slow pictures, and which part of the game they were spent in
    gc, by, n, gced, top = 0.0, {"game": 0, "drawing": 0, "waiting": 0}, 0, 0, (0, "none")
    for l in log.splitlines():
        if m := re.match(r"\[avm2-gc-time\].*?total=([\d.]+)", l): gc += float(m[1])
        elif m := re.match(r"\[slow\] (\d+) ms: script (\d+)\s+draw (\d+)\s+cpu (\d+)\s+wait (\d+)", l):
            ms, script, draw, cpu, wait = map(int, m.groups())
            if ms >= 100:
                part = max((script, "game"), (draw - wait, "drawing"), (wait, "waiting"))[1]; cleaned = gc >= .4*ms
                n += 1; by[part] += 1; gced += cleaned
                if ms > top[0]: top = (ms, part + (", memory cleaning" if cleaned else "") + (", processor idle" if cpu < ms*.3 else ""))
            gc = 0.0
        elif l.startswith("[fps]"): gc = 0.0
    return n, by, gced, top

def named(log):   # the pieces the chip hung on, and how much background the run really drew
    out, bg = [], [0, 0, 0]
    for m in re.finditer(r"since the last line (\d+) pictures, background in (\d+) of them, (\d+) draws", log): bg = [x + int(y) for x, y in zip(bg, m.groups())]
    lines = log.splitlines()
    for i, l in enumerate(lines):
        if not l.startswith("[stuck] STUCK ON"): continue
        parts = []
        for k in lines[i+1:i+42]:
            if not k.startswith("[stuck]     "): break
            parts.append(k[12:].strip())
        end = "came back" if any("finished after all" in k and l.split(",")[0][17:] in k for k in lines[i:]) else "NEVER CAME BACK"
        parts.sort(key=lambda t: -int((re.search(r"(\d+) corners", t) or [0, 0])[1]))
        out.append(f"{end}: {l[17:]}. Largest parts: " + (" / ".join(parts[:5]) or "not named") + (f" / and {len(parts)-5} more" if len(parts) > 5 else "") + (" [background in it]" if any("BACKGROUND" in t for t in parts) else " [NO background in it]"))
    return out, bg

def hunt(way, minutes):
    first = "freeze" not in guard.load(guard.BUILD/"hunt-limits.json") and not rows; since = time.time()
    limit = ["--stop-after", "3", "--then", "make OpenGL the default on this chip"] if first else []
    r = {"way": way, "min": minutes, "end": "no result line", "log": ""}; rows.append(r)
    code, out = call(["tools/hunt.py", "--bug", "freeze", "--all", "--minutes", str(minutes), *limit, f"{way}:{WAYS[way]}"], minutes*60 + 240)
    if DRY: return True
    line = next((l for l in out.splitlines() if re.match(rf"(PASS|ERROR) {way} run", l)), "")
    m = re.search(r"run \d+: (.*?) after (\d+) s", line)
    if m:
        r["end"] = ("lived" if line[:4] == "PASS" else m[1]) + f", {m[2]} s"
        r["resets"] = int(re.search(r"driver resets (\d+)", line)[1]); r["stuck"] = int(re.search(r"chip stuck (\d+)", line)[1])
        f = WIN/"hunt"/line.split("; ")[-1].strip()/"log.txt"; r["log"] = f.read_text(errors="replace") if f.exists() else ""
    else: r["end"] = f"NO RESULT ({code}): " + (out.strip().splitlines() or [""])[-1][:150]
    r["counted"] = " ".join(l.strip() for l in out.splitlines() if l.startswith("    "))[:200]
    r["data"], r["hangs"] = seen(since); results(); return "ERROR guard" not in out

def results(done=False):
    now = marks(); moved = [k for k in before if now.get(k) != before[k]] + [k for k in now if k not in before]
    o = [f"# Lunch test {time.strftime('%Y-%m-%d')}, started {time.strftime('%H:%M', time.localtime(T0))}: {'FINISHED ' + time.strftime('%H:%M') if done else 'STILL RUNNING'}",
         "His save and settings: " + (f"CHANGED: {', '.join(moved)}" if moved else "unchanged."), *steps, "",
         "| Way | Ended | fps | Pictures over 0.1 s (game/drawing/waiting; of these, cleaning) | Longest | Game memory MB | Chip memory MB | Chip busy | Hangs seen outside |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        fps = sorted(map(float, re.findall(r"^\[fps\] ([\d.]+)", r["log"], re.M))); d = r.get("data") or []; g = num(d, "gpu3d"); n, by, gc, top = slow(r["log"])
        labels = [f"{m[2]} {m[1]} s" for l in r.get("hangs", []) if (m := re.search(r"HANG ([\d.]+) s.*?: (game \w+|chip stuck|chip not measured)", l))]
        hangs = "no watcher data" if not d else "none" if not labels else "; ".join(labels[:4]) + (f" and {len(labels)-4} more" if len(labels) > 4 else "")
        o.append(f"| {r['way']} {r['min']} min | {r['end']}; resets {r.get('resets', '?')}, stuck lines {r.get('stuck', '?')} | "
                 + (f"{fps[len(fps)//2]:.0f}, worst tenth {fps[len(fps)//10]:.0f}" if fps else "missing") + " | "
                 + (f"{n} ({by['game']}/{by['drawing']}/{by['waiting']}; {gc})" if r["log"] else "missing") + f" | {top[0]} ms, {top[1]} | "
                 + f"{mb(num(d, 'private_mb')[5:])} | {mb(num(d, 'gpu_mb')[5:])} | " + (f"{sum(g)/len(g):.0f}%" if g else "missing") + f" | {hangs} |")
    every = [x for r in rows for x in r.get("data") or []]
    sp, ht, disk = num(every, "cpu_speed_pct"), num(every, "heat_c"), num(every, "disk_free_mb")
    o += ["", "## Background on against off", "| Way | Runs | Minutes played | Froze | Near-freezes (over 0.6 s) | Pictures with background |", "|---|---|---|---|---|---|"]
    for way in WAYS:
        mine = [r for r in rows if r["way"] == way and re.search(r", \d+ s$", r["end"])]
        if not mine: continue
        said = [named(r["log"]) for r in mine]; secs = sum(int(r["end"].split(", ")[-1][:-2]) for r in mine)
        o.append(f"| {way} | {len(mine)} | {secs/60:.0f} | {sum(r['end'][:5] != 'lived' for r in mine)} | {sum(len([x for x in n if x.startswith('came')]) for n, _ in said) if way != 'control' else 'not named'} | {sum(b[1] for _, b in said)} of {sum(b[0] for _, b in said)} |")
    o += ["", "## What the chip was drawing when it hung"]
    for r in rows: o += [f"- {r['way']} ({r['end']}): {x}"[:900] for x in named(r["log"])[0][-3:]]
    if o[-1][:2] == "##": o.append("- Nothing hung in a detector run.")
    if every: o += ["", "Processor speed " + (f"{min(sp):.0f} to {max(sp):.0f}% of normal" if sp else "missing") + "; heat " + (f"{min(ht):.0f} to {max(ht):.0f} C" if ht else "not reported")
                    + f"; lowest free disk {min(disk):.0f} MB; charger in: {'yes' if all(x['charger'] == '1' for x in every) else 'NOT ALL THE TIME'}."]
    if rows and rows[-1].get("counted"): o += ["", "Run counter, last answer: " + rows[-1]["counted"]]
    o += ["", *notes, "", f"A clean run is not a fix. Logs: build/win/hunt/, build/win/lunch/{WATCH.name}/, build/win/lunch/commands.log"]
    (OUT/"RESULTS.md").write_text("\n".join(o) + "\n", encoding="utf-8")

def events():   # everything Windows logged about the graphics chip, crashes and hardware since the start
    ms = int((time.time() - T0)*1000); found = []
    for log, q, what in (("System", "EventID=4101", "graphics driver resets"), ("System", "Provider[@Name='Microsoft-Windows-WHEA-Logger']", "hardware errors"),
                         ("Application", "EventID=1001", "crash reports"), ("Application", "EventID=1002", "programs that hung")):
        r = subprocess.run(["wevtutil", "qe", log, f"/q:*[System[{q} and TimeCreated[timediff(@SystemTime) <= {ms}]]]", "/f:xml"], capture_output=True, text=True, errors="replace")
        found.append(f"{what} {r.stdout.count('<Event ')}" + (" (LiveKernelEvent among them)" if "LiveKernelEvent" in r.stdout else "") if r.returncode == 0 else f"{what}: could not be read")
    return "Windows' own log since the start: " + ", ".join(found) + "."

if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--dry"]): sys.exit(__doc__)
    before = marks(); watcher = None
    if not DRY:
        end = time.time() + 40*60
        while guard.idle() < 310 and time.time() < end: time.sleep(5)   # the box goes ahead without an answer only after 5 minutes without him
        T0 = time.time(); END = T0 + 75*60
        guard.heavy("the lunch tests", 0.9); guard.screen("the lunch tests", 75)
        if guard.locked(): guard.stop("the screen is locked, so no picture could be checked")
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000003))   # stay awake while this runs; Windows forgets it when it ends
        old = OUT/f"before-{time.strftime('%H%M%S')}"; old.mkdir(parents=True); APP.mkdir(exist_ok=True); WATCH.mkdir()
        for n in ("crash-report.txt", "slow-moments.log", "graphics-resets.log", "settings.ini", "window.ini"):
            if (WIN/"app"/n).exists(): shutil.copy2(WIN/"app"/n, old/n)
        for n in ("BurritoBisonRevenge.exe", "BurritoBisonRevenge.exe.syms", "SDL3.dll", "wgpu_native.dll"):
            if not (APP/n).exists(): os.link(WIN/"app"/n, APP/n)
            elif not (APP/n).samefile(WIN/"app"/n): sys.exit(f"ERROR {APP/n} is from another build; nothing was started")
        import game_data; game_data.share(WIN/"app", APP)
        text = (WIN/"app/settings.ini").read_bytes().decode("utf-8", "replace")
        (APP/"settings.ini").write_bytes(re.sub(r"(?m)^(low_graphics\s*=\s*)1", r"\g<1>0", text).encode("utf-8"))
        watcher = subprocess.Popen([sys.executable, "-I", str(ROOT/"tools/watch.py"), str(WATCH), str(os.getpid())], stdout=open(OUT/"watch.log", "w"), stderr=subprocess.STDOUT)
        results()
    proved = True   # hunt.py checks its own proof (passed 12:41 today) before every run and refuses without it
    steps.append("The test was seen noticing a frozen and a black game at 12:41 today; hunt.py checks that proof is still valid before every run.")
    skipped, halted = [], False
    for way, minutes in PLAN if proved else []:
        if halted or left() - KEEP < minutes*60 + 100: skipped.append(f"{way} {minutes} min")
        elif not hunt(way, minutes): halted = True; notes.append("A guard stopped the hunts; see the last row.")
    if skipped: notes.append("Not run: " + ", ".join(skipped) + ".")
    fine = frozen = 0; stop = min(END, time.time() + 8*60); why = []
    first = "freeze-recording" not in guard.load(guard.BUILD/"hunt-limits.json")
    while fine + frozen < 30 and frozen < 4 and stop - time.time() > 45:   # it stops at each freeze, so it is started again
        code, out = call(["tools/cut_replay.py", "try", str(30 - fine - frozen), "none"], stop - time.time(), {"LIMIT": "1", "THEN": "use live play only"} if first else {})
        first = False; got = re.findall(r"^run \d+ drop none: (FROZE|fine) \((.*)\)", out, re.M)
        fine += sum(g[0] == "fine" for g in got); frozen += sum(g[0] == "FROZE" for g in got); why += [g[1] for g in got if g[0] == "FROZE"]
        if DRY or not got or "ERROR" in out: why += [l[:200] for l in out.splitlines() if "Error" in l or "ERROR" in l]; break
    notes.append(f"Recording replayed without the game: {fine + frozen} times, froze {frozen}" + (f" ({'; '.join(why[:4])})" if why else "") + ".")
    if DRY: print("\n".join(steps + notes)); sys.exit()
    (WATCH/"stop").touch()
    try:
        if watcher.wait(15): notes.append(f"The watcher ended badly ({watcher.returncode}); see watch.log.")
    except subprocess.TimeoutExpired: watcher.kill(); notes.append("The watcher had to be stopped by force.")
    still = guard.running("BurritoBisonRevenge.exe", "gfxrecon-replay.exe")
    notes += [events(), f"Still open: {still}." if still else "No game left open.", f"Free disk at the end: {shutil.disk_usage(ROOT).free/1e6:.0f} MB."]
    results(True); print("DONE")
