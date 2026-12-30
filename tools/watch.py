"""Watches the game from outside while a test plays it: one CSV per game, one row a second, and every hang with a label.
usage: python -I tools/watch.py <folder> <pid to live with> [--pid N]     (tools/lunch.py starts it; it only reads)
It ends when that pid ends or a file called "stop" appears in the folder. --pid watches one program, for trying it out.
A hang = the window has not answered for 0.7 s. Labels, from what was busy during the hang:
  game busy = its main thread was working; chip stuck = only the graphics chip was; game waiting = neither."""
import csv, ctypes, pathlib, shutil, sys, time
from ctypes import wintypes as W
k, dbg = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("dbghelp", use_last_error=True)
u, pdh, psapi = ctypes.windll.user32, ctypes.windll.pdh, ctypes.windll.psapi
k.OpenProcess.restype = k.OpenThread.restype = k.CreateToolhelp32Snapshot.restype = k.CreateFileW.restype = W.HANDLE
u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, ctypes.c_void_p]
dbg.MiniDumpWriteDump.argtypes = [W.HANDLE, W.DWORD, W.HANDLE, W.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
H = W.HANDLE
class Proc(ctypes.Structure): _fields_ = [("size", W.DWORD), ("use", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_size_t), ("mod", W.DWORD), ("threads", W.DWORD), ("parent", W.DWORD), ("pri", ctypes.c_long), ("flags", W.DWORD), ("exe", ctypes.c_wchar*260)]
class Thread(ctypes.Structure): _fields_ = [("size", W.DWORD), ("use", W.DWORD), ("tid", W.DWORD), ("pid", W.DWORD), ("pri", ctypes.c_long), ("delta", ctypes.c_long), ("flags", W.DWORD)]
class Mem(ctypes.Structure): _fields_ = [("cb", W.DWORD), ("faults", W.DWORD)] + [(n, ctypes.c_size_t) for n in "peakws ws a b c d page peakpage private".split()]
class Ram(ctypes.Structure): _fields_ = [("len", W.DWORD), ("load", W.DWORD)] + [(n, ctypes.c_uint64) for n in "total avail pagetotal pageavail vt va ve".split()]
class Power(ctypes.Structure): _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("saver", ctypes.c_ubyte), ("life", W.DWORD), ("full", W.DWORD)]
class Item(ctypes.Structure): _fields_ = [("name", ctypes.c_wchar_p), ("status", W.DWORD), ("pad", W.DWORD), ("value", ctypes.c_double)]

def snap(flag, kind, first, nxt):
    s = k.CreateToolhelp32Snapshot(flag, 0); e = kind(); e.size = ctypes.sizeof(kind); out = []
    ok = first(H(s), ctypes.byref(e))
    while ok:
        out.append((e.pid, e.exe) if kind is Proc else (e.pid, e.tid)); ok = nxt(H(s), ctypes.byref(e))
    k.CloseHandle(H(s)); return out
def games(): return [p for p, n in snap(2, Proc, k.Process32FirstW, k.Process32NextW) if n.lower() == "burritobisonrevenge.exe"]
def times(fn, h):   # (made, seconds of processor used)
    t = [W.FILETIME() for _ in range(4)]
    if not fn(H(h), *map(ctypes.byref, t)): return None
    v = [(x.dwHighDateTime << 32 | x.dwLowDateTime) / 1e7 for x in t]; return v[0], v[2] + v[3]

class Counters:   # Windows' own performance counters
    PATHS = {"gpu": r"\GPU Engine(*)\Utilization Percentage", "vram": r"\GPU Process Memory(*)\Shared Usage",
             "perf": r"\Processor Information(_Total)\% Processor Performance", "heat": r"\Thermal Zone Information(*)\Temperature"}
    def __init__(self):
        self.q = H(); pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.q)); self.c = {}
        for n, p in self.PATHS.items():
            c = H()
            if pdh.PdhAddEnglishCounterW(self.q, ctypes.c_wchar_p(p), 0, ctypes.byref(c)) == 0: self.c[n] = c
        self.collect()
    def collect(self): pdh.PdhCollectQueryData(self.q)
    def all(self, n):
        size, count = W.DWORD(0), W.DWORD(0)
        if n not in self.c: return None
        pdh.PdhGetFormattedCounterArrayW(self.c[n], 0x8200, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value: return None
        b = ctypes.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(self.c[n], 0x8200, ctypes.byref(size), ctypes.byref(count), b): return None
        return [(i.name, i.value) for i in (Item*count.value).from_buffer(b) if i.status in (0, 1)]
    def gpu(self, pid):
        a = self.all("gpu"); return None if a is None else sum(v for n, v in a if f"pid_{pid}_" in n and "engtype_3D" in n)
    def vram(self, pid):
        a = self.all("vram"); return None if a is None else sum(v for n, v in a if f"pid_{pid}_" in n) / 1e6
    def one(self, n):
        a = self.all(n); return max(v for _, v in a) if a else None

class Game:
    COLS = "clock secs main_cpu all_cpu gpu3d gpu_mb private_mb ram_mb handles longest_silence_ms cpu_speed_pct heat_c pc_free_mb disk_free_mb charger battery".split()
    def __init__(self, pid, out, c):
        self.pid, self.out, self.c, self.t0 = pid, out, c, time.time()
        self.h = k.OpenProcess(0x101450, False, pid)
        self.name = f"{time.strftime('%H%M%S')}-{pid}"; self.f = open(out/f"{self.name}.csv", "w", newline="", buffering=1)
        self.w = csv.writer(self.f); self.w.writerow(self.COLS)
        self.win = self.main = self.hang = None; self.ok = time.time(); self.silence = self.dumps = 0
        self.cpu = self.before = self.used()
    def alive(self): return bool(self.h) and k.WaitForSingleObject(H(self.h), 0) == 258
    def used(self):
        if not self.main:   # the first thread made is the main one
            made = []
            for p, t in snap(4, Thread, k.Thread32First, k.Thread32Next):
                if p == self.pid and (h := k.OpenThread(0x40, False, t)):
                    x = times(k.GetThreadTimes, h); made.append((x[0] if x else 9e99, h))
            made.sort(); self.main = made[0][1] if made else None
            for _, h in made[1:]: k.CloseHandle(H(h))
        m = times(k.GetThreadTimes, self.main) if self.main else None; a = times(k.GetProcessTimes, self.h)
        return time.time(), m[1] if m else 0, a[1] if a else 0
    def window(self):
        hit = []
        @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        def cb(h, _):
            p = W.DWORD(); u.GetWindowThreadProcessId(W.HWND(h), ctypes.byref(p))
            if p.value == self.pid and u.IsWindowVisible(W.HWND(h)): hit.append(h)
            return True
        u.EnumWindows(cb, 0); return hit[0] if hit else None
    def poll(self):
        if self.hang and not self.alive(): return   # close() reports it, with its whole length
        if not self.win or not u.IsWindow(W.HWND(self.win)): self.win = self.window(); self.ok = time.time(); self.before = self.used(); return
        t = time.time(); yes = u.SendMessageTimeoutW(self.win, 0, 0, 0, 2, 250, None); now = time.time(); gap = now - self.ok
        self.silence = max(self.silence, now - t if yes and not self.hang else gap)
        if yes:
            if self.hang: self.chip(); self.label(gap); self.end(gap, "it came back")
            self.ok = now; self.before = self.used()
        elif gap >= .7:
            if not self.hang: self.hang = {"gpu": [], "dumped": False}; self.c.collect()
            else: self.chip()
            self.label(gap)
            if gap >= 3 and not self.hang["dumped"]:
                self.hang["dumped"] = True; self.say(f"3 s without an answer: {self.hang['label']}")
                if self.dumps < 5: self.dumps += 1; self.dump()
    def chip(self):
        self.c.collect(); v = self.c.gpu(self.pid)
        if v is not None: self.hang["gpu"].append(v)
    def label(self, gap):
        n = self.used(); cpu = 100*(n[1] - self.before[1]) / max(.001, n[0] - self.before[0]); g = self.hang["gpu"]; gpu = sum(g)/len(g) if g else None
        self.hang["label"] = ("game busy" if cpu >= 50 else "chip not measured" if gpu is None else "chip stuck" if gpu >= 50 else "game waiting") + \
            f" (main thread {cpu:.0f}%, chip {'?' if gpu is None else f'{gpu:.0f}%'})"
    def say(self, text):
        with open(self.out/"hangs.txt", "a") as f: f.write(f"{time.strftime('%H:%M:%S')} {self.name} at {time.time()-self.t0:.0f} s: {text}\n")
    def end(self, gap, how): self.say(f"HANG {gap:.1f} s, {how}: {self.hang['label']}"); self.hang = None
    def dump(self):
        p = self.out/f"{self.name}-{self.dumps}.dmp"; f = k.CreateFileW(str(p), 0x40000000, 0, None, 2, 0x80, None)
        ok = dbg.MiniDumpWriteDump(self.h, self.pid, f, 0x1000, None, None, None); err = ctypes.get_last_error(); k.CloseHandle(H(f))
        self.say(f"snapshot {p.name} {p.stat().st_size//1024} KB" if ok else f"snapshot failed ({err & 0xffffffff:x})")
    def row(self):
        n = self.used(); dt = max(.001, n[0] - self.cpu[0]); m = Mem(); m.cb = ctypes.sizeof(m); psapi.GetProcessMemoryInfo(H(self.h), ctypes.byref(m), m.cb)
        r = Ram(); r.len = ctypes.sizeof(r); k.GlobalMemoryStatusEx(ctypes.byref(r)); p = Power(); k.GetSystemPowerStatus(ctypes.byref(p)); c = self.c
        hc = W.DWORD(); k.GetProcessHandleCount(H(self.h), ctypes.byref(hc)); heat = c.one("heat"); f = lambda v: "" if v is None else round(v)
        self.w.writerow([time.strftime("%H:%M:%S"), round(n[0]-self.t0, 1), f(100*(n[1]-self.cpu[1])/dt), f(100*(n[2]-self.cpu[2])/dt), f(c.gpu(self.pid)), f(c.vram(self.pid)),
            m.private//1000000, m.ws//1000000, hc.value, f(1000*self.silence), f(c.one("perf")), f(heat - 273 if heat else None), r.avail//1000000, shutil.disk_usage(self.out).free//1000000, p.ac, p.pct])
        self.cpu = n; self.silence = 0
    def close(self):
        if self.hang: self.end(time.time() - self.ok, "then it was closed or died")
        self.f.close(); k.CloseHandle(H(self.h))
        if self.main: k.CloseHandle(H(self.main))

if __name__ == "__main__":
    out = pathlib.Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True); boss = k.OpenProcess(0x100000, False, int(sys.argv[2]))
    only = int(sys.argv[4]) if sys.argv[3:4] == ["--pid"] else None
    c, live, tick = Counters(), {}, 0
    while k.WaitForSingleObject(H(boss), 0) == 258 and not (out/"stop").exists():
        t = time.time()
        for g in [g for g in live.values() if not g.alive()]: g.close(); del live[g.pid]
        for g in live.values(): g.poll()
        if t - tick >= 1:
            tick = t
            if not any(g.hang for g in live.values()): c.collect()
            for g in live.values(): g.row()
            for p in [only] if only else games():
                if p not in live and (g := Game(p, out, c)).alive(): live[p] = g
        time.sleep(max(.02, .25 - (time.time() - t)))
    for g in live.values(): g.close()
    print(f"watcher used {time.process_time():.1f} s of processor")
