"""Stops a build or test that would break this project's rules. The other tools call it; nothing here is run by hand.
heavy()   one heavy job at a time, enough disk space, and never while the game is open
screen()  asks on screen before a test opens a window; the answer is No unless Yes is pressed
Bug()     a hunt has a time limit set before it starts, and every run is counted (tools/hunt.py, tools/cut_replay.py)
proof()   a test may not judge a build until it has failed on a broken one (tools/prove.py)
ran()     remembers which program file has survived a real run (tools/handover.py)"""
import ctypes, hashlib, json, msvcrt, os, pathlib, shutil, subprocess, sys, time
ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT/"build"
COUNTER = os.environ.get("BBR_COUNTER")   # bug_runs.py, if it is somewhere else
TESTS = {"same": 3, "check": 1, "hunt": 2, "player": 1, "fly": 2}   # how many ways of breaking the game each must catch
_lock = None

def stop(why): sys.exit(f"ERROR guard: {why}")
def load(path): return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8"); tmp.replace(path)
def digest(*files):
    h = hashlib.sha256()
    for f in files:
        with open(f, "rb") as s:
            while part := s.read(1 << 22): h.update(part)
    return h.hexdigest()[:16]

def running(*names):
    r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout.lower()
    return [n for n in names if f'"{n.lower()}"' in r]

def heavy(what, need_gb):
    """Call once at the start. Windows drops the lock when the program ends, however it ends."""
    global _lock
    free = shutil.disk_usage(ROOT).free / 1e9
    if free < need_gb: stop(f"{what} needs {need_gb:g} GB free and the disk has {free:.1f}. Nothing was started.")
    if _lock or os.environ.get("BBR_HEAVY") == str(ROOT): return   # part of a job that already holds the lock
    BUILD.mkdir(exist_ok=True); note = BUILD/"heavy.txt"
    f = open(BUILD/"heavy.lock", "a+b"); f.seek(0)
    try: msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError: stop(f"another heavy job is running ({note.read_text(errors='replace') if note.exists() else 'unknown'}). One at a time.")
    busy = running("BurritoBisonRevenge.exe", "gfxrecon-replay.exe")
    if busy: stop(f"{busy[0]} is open, maybe being played. Close it first; {what} was not started.")
    _lock = f; note.write_text(f"{what}, since {time.strftime('%H:%M')}")
    os.environ["BBR_HEAVY"] = str(ROOT)

def idle():   # seconds since the mouse or keyboard was last used
    class Last(ctypes.Structure): _fields_ = [("size", ctypes.c_uint), ("at", ctypes.c_uint)]
    l = Last(8, 0); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(l))
    return ((ctypes.windll.kernel32.GetTickCount() - l.at) & 0xffffffff) / 1000

def locked():
    u = ctypes.windll.user32; u.OpenInputDesktop.restype = ctypes.c_void_p
    h = u.OpenInputDesktop(0, False, 0x100)
    if h: u.CloseDesktop(ctypes.c_void_p(h))
    return not h

ALWAYS_YES = True   # the owner, Dec 30: tests open their window without asking. False brings the question back.

def screen(what, minutes=0):
    """Yes: go. No: stop. No answer in a minute: go only if nobody has touched the PC for 5 minutes."""
    if os.environ.get("BBR_SCREEN") == str(ROOT): return
    if ALWAYS_YES: return
    text = f"TEST wants to open a game window: {what}" + (f", about {minutes:g} minutes" if minutes else "") + ".\n\nIs that OK now?"
    answer = 32000
    if not locked():   # Yes/No, question, No is the default, on top
        answer = ctypes.windll.user32.MessageBoxTimeoutW(None, text, "Burrito Bison TEST", 0x4 | 0x20 | 0x100 | 0x40000, 0, 60000)
    if answer != 6 and not (answer == 32000 and idle() > 300):
        stop("the screen is in use (answered No)." if answer == 7 else "nobody answered and the PC is in use. Ask first.")
    os.environ["BBR_SCREEN"] = str(ROOT)

class Bug:
    """--bug <name> on every hunt. The first one also needs --stop-after <hours> and --then "<what happens instead>"."""
    def __init__(self, name, hours=None, then=None):
        self.name, self.path = name, BUILD/"hunt-limits.json"
        self.counter = pathlib.Path(COUNTER) if COUNTER else pathlib.Path.home()/"Documents/brain/scripts/claude-setup/bug_runs.py"
        if not self.counter.is_file(): stop(f"the run counter is missing: {self.counter}")
        d = load(self.path)
        if name not in d:
            if not hours or not then: stop(f'"{name}" has no time limit yet. Add --stop-after <hours> --then "<what to do instead>".')
            d[name] = {"hours": hours, "then": then, "spent": 0, "control": None}; save(self.path, d)
        elif hours or then: stop(f'"{name}" already has a limit: {d[name]["hours"]:g} h, then {d[name]["then"]}. Only the owner moves it, in {self.path.name}.')
        self.left()
    def left(self, seconds=0):
        """Stops if the limit is used up, or a run this long would pass it."""
        b = load(self.path)[self.name]; left = b["hours"]*3600 - b["spent"]
        if left <= seconds: stop(f'time limit for "{self.name}": {b["spent"]/3600:.1f} of {b["hours"]:g} h used, no room for another run. Now: {b["then"]}.')
        return left
    def spend(self, seconds):
        d = load(self.path); d[self.name]["spent"] += seconds; save(self.path, d)
    def version(self, way, what):
        """'control' has to stay the same unchanged program; anything else gets a mark, so two programs never share a score."""
        if way != "control": return f"{way}-{what[:6]}"
        d = load(self.path); was = d[self.name]["control"]
        if was not in (None, what): stop("this 'control' is not the unchanged program counted before. Give it another name.")
        d[self.name]["control"] = what; save(self.path, d)
        return way
    def count(self, version, failed, seconds, note=""):
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(self.counter), "add", self.name, version, "fail" if failed else "clean",
                            "--secs", str(int(seconds)), "--note", note or "-"], capture_output=True, text=True, encoding="utf-8")
        if r.returncode: stop(f"the run could not be counted: {r.stdout[-300:]}{r.stderr[-300:]}")
        return r.stdout.strip()

def proof_key(test): return digest(*(ROOT/"tools"/f"{n}.py" for n in dict.fromkeys((test, "gamewin", "player", *(["bars"] if test == "fly" else [])))))
def proving(): return os.environ.get("BBR_PROVING") == str(ROOT)
def proof(test):
    if proving(): return
    if load(BUILD/"proof.json").get(test) != proof_key(test):
        stop(f"{test}.py has not been seen to fail since it last changed, so its PASS means nothing. Run: python -I tools/prove.py {test}")

def ran(exe, seconds, how):
    if proving() or seconds < 60: return
    d = load(BUILD/"runs.json"); d[digest(exe)] = {"when": time.strftime("%Y-%m-%d %H:%M"), "seconds": int(seconds), "how": how}
    save(BUILD/"runs.json", d)
