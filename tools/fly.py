"""Fly the same flight every time, take pictures on fixed frames and look for missing rows (tools/bars.py).
usage: python -I tools/fly.py <new folder> [size=1781x993] [first=900] [last=3000] [step=30] [way=survival|story]
       [app=<folder>] [save=<folder>] [clicks=x,y@frame+x,y@frame] [gap=25] [NAME=value ...]
PASS = every picture was taken, the flight ended by itself, and they are neither black, all alike nor missing rows.
The game's settings are the ones in settings.ini. The save is a copy (build/win/check/fly-save), never the real one."""
import sys, time, shutil, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import gamewin, bars
from PIL import Image
if len(sys.argv) < 2: sys.exit(__doc__)
gamewin.guard.proof("fly")
o = dict(size="1749x984", first="900", last="3000", step="30", way="survival", app="", save="", clicks="", gap="25")
env = {}
for a in sys.argv[2:]: k, v = a.split("=", 1); (o if k in o else env)[k] = v
top = pathlib.Path(sys.argv[1]).resolve(); top.mkdir(parents=True)
keep = gamewin.root/"build/win/check/fly-save"; keep.mkdir(parents=True, exist_ok=True)   # one for all flights: its picture store is 200 MB
for f in pathlib.Path(o["save"] or gamewin.root/"build/win/my-save-2026-12-30-1940").glob("localhost*"): shutil.copy(f, keep)
first, last, step, gap = (int(o[k]) for k in ("first", "last", "step", "gap"))
click = lambda f, x, y: [(f, "m", x, y), (f+2, "d", x, y), (f+4, "u", x, y)]
lines = click(120, *((259, 366) if o["way"] == "survival" else (98, 366))) + click(330, 678, 437) + click(620, 360, 300)
if o["clicks"]:
    for c in o["clicks"].split("+"): p, f = c.split("@"); lines += click(int(f), *map(float, p.split(",")))
else:
    for f in range(700, last, gap): lines += click(f, 360, 240)
lines += [(f, "s", 0, 0) for f in range(first, last+1, step)]
(top/"play.txt").write_text("".join("%d %s %g %g\n" % l for l in sorted(lines, key=lambda l: l[0])))
if o["app"]: gamewin.exe = pathlib.Path(o["app"]).resolve()/"BurritoBisonRevenge.exe"
g = gamewin.Game(top, keep, **{"BBR_NOINTRO": "1", "BBR_FPS": "2", "BBR_WINDOW": o["size"], "BBR_BIGSCREEN": "1", "BBR_PLAY": str(top/"play.txt"), **env})
done, bad, moved, black, seen, ended = 0, [], time.time(), 0, set(), False
while g.alive() and time.time() - moved < 60:
    marks = [l.split()[1] for l in g.text().splitlines() if l.startswith("[play] ") and len(l.split()) > 1]
    if len(marks) == done: time.sleep(.03); continue
    if marks[done] == "end": ended = True; break
    time.sleep(.12); p = top/f"{int(marks[done]):05}.png"
    try: g.shot(p)
    except gamewin.Frozen: break
    r = bars.rows(p); pic = Image.open(p).convert("RGB"); black += max(hi for _, hi in pic.getextrema()) < 8; seen.add(hash(pic.tobytes()))
    if len(r) >= bars.ROWS: bad.append((marks[done], len(r)))
    done += 1; moved = time.time(); g.send("g")
want, why = len(range(first, last+1, step)), []
if not ended: why.append(f"closed or froze after picture {done} of {want}, exit code {g.p.poll()}")
elif done != want: why.append(f"{done} pictures instead of {want}")
if black * 2 > done: why.append(f"{black} of {done} pictures are black")
elif done > 1 and len(seen) == 1: why.append("every picture is the same")
g.close()
if why: print("ERROR fly:", "; ".join(why))
elif not bad: gamewin.guard.ran(gamewin.exe, time.time() - g.t0, "fly")
print([l for l in g.text().splitlines() if l.startswith("picture:")][-1:]); print("ERROR" if bad else "PASS", f"bars: {len(bad)} of {done} pictures have missing rows", bad[:30]); sys.exit(1 if bad or why or not done else 0)
