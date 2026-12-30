"""Waits until the PC has been untouched for 5 minutes (the screen box's own rule), then runs hunt.py with what it was given.
usage: python -I tools/when_away.py <hunt.py arguments>"""
import pathlib, subprocess, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import guard
end = time.time() + 40*60
while guard.idle() < 310 and time.time() < end: time.sleep(3)
sys.exit(subprocess.run([sys.executable, "-I", "-X", "utf8", str(guard.ROOT/"tools/hunt.py"), *sys.argv[1:]], cwd=guard.ROOT).returncode)
