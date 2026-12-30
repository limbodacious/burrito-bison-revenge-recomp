"""Does interrupting the graphics chip bring the freeze? Plays hunt.py's runs; while a run whose name starts with "poked" plays, poke.exe interrupts the chip.
usage: python -I tools/poke_along.py <pause between interruptions, ms> <hunt.py arguments>
Waits until the PC is untouched, like when_away.py. Starts and stops only its own poke.exe. Its log: build/win/lunch/poke.log"""
import pathlib, subprocess, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import guard
WIN = guard.ROOT/"build/win"; EXE = WIN/"lunch/poke.exe"; gap = sys.argv[1]
end = time.time() + 40*60
while guard.idle() < 310 and time.time() < end: time.sleep(3)
had = {d.name for d in (WIN/"hunt").iterdir() if d.is_dir()}
hunt = subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(guard.ROOT/"tools/hunt.py"), *sys.argv[2:]], cwd=guard.ROOT)
poke = None; on = ""
with open(WIN/"lunch/poke.log", "a", encoding="utf-8") as log:
    while hunt.poll() is None:
        new = sorted(d.name for d in (WIN/"hunt").iterdir() if d.is_dir() and d.name not in had); now = new[-1] if new else ""
        want = now.split("-", 2)[-1].startswith("poked") and (WIN/"hunt"/now/"log.txt").exists() and not (WIN/"hunt"/now/"end.png").exists()
        if poke is not None and (now != on or not want or poke.poll() is not None):
            if poke.poll() is None: poke.kill()
            poke.wait(); poke = None
        if want and poke is None:   # after a reset it starts again, so every second of the run is interrupted
            if on != now: log.write(f"--- {now}, every {gap} ms\n"); log.flush()
            on = now; poke = subprocess.Popen([str(EXE), gap, "600"], stdout=log, stderr=log, creationflags=0x08000000); time.sleep(1)
        time.sleep(0.5)
    if poke is not None and poke.poll() is None: poke.kill(); poke.wait()
sys.exit(hunt.returncode)
