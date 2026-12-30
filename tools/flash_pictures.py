"""Answer-key pictures: the same screens, by the same clicks, from the real Flash game and from the Windows build.
usage: python -I tools/flash_pictures.py [--list] [--port | --both] [--only name,name] [--exe <program>] [--out <folder name>] [K=V ...]
No flag takes the Flash set; --port the build's set; K=V go to the build (a fix switch). --only runs the sessions that
hold those screens. Pictures: build/win/answer-key/<flash|port>/<screen>__<n>.png; tools/compare_pictures.py judges them.
Flash runs a copy of game.swf from a new folder: its saves are keyed by that path, so no save that exists is touched.
The copy's web addresses are broken on purpose (.c0m), so a click or a ping can reach nobody."""
import base64, ctypes, os, pathlib, re, struct, subprocess, sys, time, zlib
from ctypes import wintypes as W
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT/"build/win/answer-key"
PLAYER = pathlib.Path("C:/Flashpoint/FPSoftware/Flash/flashplayer_32_sa.exe")
BLUE = (25, 172, 245)   # every button of the game
FRAMES, GAP = 6, .13    # pictures of a moving screen: the other side is compared with the nearest one
FLY = 60                # s a flight to the results is guessed to take, for the estimate only

# ---- the saves: only what differs from a new game (the game keeps its own value for a key that is missing)
SEEN = dict(newUser2=False, tutorialShown=True, tutoStomp=True, tutoDoor=True, notifiedShop=True, gold=99999,
            **{"notified" + n: True for n in ("SpawnFatty", "SpawnRocket", "SpawnPlane", "SpawnCar", "SpawnPropeller",
               "Cash", "Explosive", "SpawnNyan", "Balloon", "Pantsonfire", "SpawnPolice", "SpawnBerzerk")})
SAVES = {"new": {}, "seen": SEEN, "firstshop": {**SEEN, "notifiedShop": False}, "finished": {**SEEN, "finishedGame": True}}

# ---- the screens. Places are stage pixels, read from the symbols of game.swf at the frame each screen stops on.
def click(x, y, wait=1.0): return [("click", x, y), ("wait", wait)]
def still(name): return [("shot", name, "still")]
def moving(name): return [("shot", name, "moving")]
def loose(name): return [("shot", name, "loose")]   # random: shown side by side, not judged
PLAY, SHOP_PLAY = (98, 366), (543, 401)
GUIDES = dict(launchmeter=(84, 93), doors=(161, 93), rocketslam=(238, 93), pantsonfire=(315, 93), fatty=(84, 166),
              rocket=(161, 166), plane=(238, 166), nyan=(315, 166), propeller=(84, 240), cash=(161, 240),
              explosive=(238, 240), car=(315, 240), balloon=(84, 314), police=(161, 314))
SESSIONS = [   # name, save, steps
    ("new", "new", moving("title_new") + click(*PLAY, 6) + moving("comic1") + click(651, 427, 6) + moving("comic2")
        + click(651, 427, 6) + moving("comic3") + click(651, 427, 6) + moving("comic4") + click(618, 427, 5)
        + moving("launch_tutorial") + click(229, 78, 1.5) + moving("launch_meter_new") + click(360, 300, 1.6)
        + moving("stomp_tutorial") + click(634, 91, .8) + loose("flight_new_1") + [("wait", 2)] + loose("flight_new_2")),
    ("title", "seen", moving("title") + click(259, 366, 2) + still("survival_locked") + click(483, 166, 1.5)
        + click(258, 429, 2.5) + still("reset_confirm")),
    ("shop", "seen", click(*PLAY, 4) + moving("shop_burrito") + click(150, 424, 1.5) + moving("shop_gummy")
        + click(233, 424, 1.5) + moving("shop_opponent") + click(316, 424, 1.5) + moving("shop_pet")
        + click(401, 37, 2) + moving("shop_missions") + click(665, 54, 1.5) + click(459, 37, 2) + still("achievements")
        + click(691, 28, 1.5) + click(292, 37, 2) + moving("money_popup")),
    ("firstshop", "firstshop", click(*PLAY, 4) + moving("shop_first_tutorial")),
    ("game", "seen", click(*PLAY, 4) + click(*SHOP_PLAY, 5) + moving("launch_meter") + click(615, 34, 2) + moving("pause")
        + click(499, 425, 1.5) + click(579, 32, 2) + still("help_blank")
        + [s for n, at in GUIDES.items() for s in click(*at, 1) + still("help_" + n)]
        + click(691, 37, 1.5) + [("fly",)] + moving("missions_board") + click(358, 424, 7) + loose("result")
        + still("result_adbox")),
    ("survival", "finished", moving("title_finished") + click(259, 366, 4) + moving("survival_shop")
        + click(*SHOP_PLAY, 5) + click(360, 300, 2) + moving("survival_tutorial")),
]
# result_adbox is the results picture cut to the advert box: the only part of that screen that is not random
CROPS = {"result_adbox": (20, 140, 400, 400)}
NOT_COVERED = ("the Juicy Beast intro (its outer file goes online: ads and Kongregate), the endings and the new-opponent and "
    "survival-unlocked popups (need the last door or a beaten boss), the door tutorial and the first-time gummy popups "
    "(random in flight; their art is on the help pages), berzerk and other special moves (random)")

# ---- files
def save_string(values):   # the game's own save text (interfaceUtils/Saver.as)
    v = lambda x: ("__true__" if x else "__false__") if isinstance(x, bool) else str(x)
    text = "(0>__{" + "".join(f"(1>__TAG__{k}={v(x)}<1)" for k, x in values.items()) + "}<0)"
    return base64.b64encode(zlib.compress(text.encode(), 9)).decode()

def saves(name):   # sound off on both sides: Flash has no switch for it from outside
    return {"storyParamsO": save_string({**SAVES[name], "myAccessKey": "storyParams", "exists": True}),
            "settingsO": save_string(dict(quality="high", sfx=False, music=False, myAccessKey="settings", exists=True))}

def u29(n):
    if n < 0x80: return bytes([n])
    if n < 0x4000: return bytes([n >> 7 | 0x80, n & 0x7f])
    return bytes([n >> 14 | 0x80, n >> 7 & 0x7f | 0x80, n & 0x7f])

def port_save(folder, name):   # the build's save file: an AMF3 .sol with one string
    folder.mkdir(parents=True, exist_ok=True)
    for key, data in saves(name).items():
        body = (b"TCSO\0\4\0\0\0\0" + struct.pack(">H", len(key)) + key.encode() + b"\0\0\0\3"
                + u29(6 << 1 | 1) + b"string\6" + u29(len(data) << 1 | 1) + data.encode() + b"\0")
        (folder/f"localhost%2Ftest.swf%2F{key}").write_bytes(b"\0\xbf" + struct.pack(">I", len(body)) + body)

def seeder(name):
    """A tiny old-style (AVM1) movie that writes those saves. Run from the path the game will have, Flash files
    them under the game's name, and no file of Flash's is ever written by hand."""
    def push(*items):
        d = b"".join(b"\7" + struct.pack("<i", i) if isinstance(i, int) else b"\0" + i.encode() + b"\0" for i in items)
        return b"\x96" + struct.pack("<H", len(d)) + d
    get, call, set_, pop, local = b"\x1c", b"\x52", b"\x4f", b"\x17", b"\x3c"
    code = b""
    for key, data in saves(name).items():
        code += push("so") + push(key, 1, "SharedObject") + get + push("getLocal") + call + local
        code += push("so") + get + push("data") + b"\x4e" + push("string", data) + set_
        code += push(0, "so") + get + push("flush") + call + pop
    code += b"\x07\x00"   # stop, end
    rect = int("01111" + "".join(f"{v:015b}" for v in (0, 14400, 0, 9600)), 2) << 5   # 720x480 in twentieths
    tag = lambda t, d: struct.pack("<HI", t << 6 | 63, len(d)) + d
    body = rect.to_bytes(9, "big") + struct.pack("<HH", 45 << 8, 1) + tag(69, bytes(4)) + tag(12, code) + tag(1, b"") + tag(0, b"")
    return b"FWS\x08" + struct.pack("<I", 8 + len(body)) + body

def game_copy():   # game.swf with every web address broken, same length
    raw = (ROOT/"game.swf").read_bytes()
    body, n = re.subn(rb"(?i)(playtomic|gamersafe|cpmstar|adultswim|twitter|facebook|google|juicybeast|kongregate)\.com",
                      rb"\1.c0m", zlib.decompress(raw[8:]))
    if not n: sys.exit("ERROR flash: no web address found in game.swf, so it is not the file this expects")
    return raw[:8] + zlib.compress(body, 9)

# ---- the two programs, driven the same way: click(x, y), look() -> picture, shot(path), alive(), close()
class Flash:
    def __init__(self, folder, save):
        import gamewin
        self.gw, self.folder = gamewin, folder
        folder.mkdir(parents=True)
        swf = folder/"game.swf"
        swf.write_bytes(seeder(save)); self.open(swf); time.sleep(3); self.close(polite=True)
        swf.write_bytes(game_copy()); self.open(swf); time.sleep(6)
        self.fit()

    def open(self, swf):
        si = subprocess.STARTUPINFO(); si.dwFlags = subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 4   # no focus
        env = {**os.environ, "__COMPAT_LAYER": "HighDpiAware"}   # this process only: true pixels, not stretched
        self.p = subprocess.Popen([str(PLAYER), str(swf)], cwd=swf.parent, startupinfo=si, env=env)
        for _ in range(100):
            if self.windows(): break
            time.sleep(.1)
        else: self.close(); raise RuntimeError("Flash Player showed no window")
        self.h = self.windows()[0]
        self.gw.u.SetWindowTextW(W.HWND(self.h), "TEST - Flash answer key")

    def windows(self):   # only this process's own
        u, hit = self.gw.u, []
        @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        def cb(h, _):
            pid = W.DWORD(); u.GetWindowThreadProcessId(W.HWND(h), ctypes.byref(pid))
            if pid.value == self.p.pid and u.IsWindowVisible(W.HWND(h)): hit.append(h)
            return True
        u.EnumWindows(cb, 0); return hit

    def window(self): return self.h if self.h in self.windows() else None
    def answers(self, h): return self.gw.Game.answers(self, h)

    def fit(self):   # the part inside frame and menu bar becomes exactly the stage
        u = self.gw.u; h = W.HWND(self.h)
        u.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
        for _ in range(5):
            c, o = W.RECT(), W.RECT(); u.GetClientRect(h, ctypes.byref(c)); u.GetWindowRect(h, ctypes.byref(o))
            if (c.right, c.bottom) == (720, 480): return
            u.SetWindowPos(h, None, 0, 0, o.right - o.left + 720 - c.right, o.bottom - o.top + 480 - c.bottom, 0x16)   # no move, order or focus
            time.sleep(.3)
        self.close(); raise RuntimeError(f"could not size Flash to 720x480 (it is {c.right}x{c.bottom})")

    def click(self, x, y):   # posted to Flash's own window: the real mouse stays where it is
        u = self.gw.u; h = W.HWND(self.h)
        u.ChildWindowFromPoint.restype = W.HWND; u.ChildWindowFromPoint.argtypes = [W.HWND, W.POINT]
        child = u.ChildWindowFromPoint(h, W.POINT(x, y))
        at = y << 16 | x
        for message, held in ((0x200, 0), (0x201, 1), (0x202, 0)):
            u.PostMessageW(child or h, message, held, at); time.sleep(.07)

    def shot(self, path):
        if len(self.windows()) > 1: raise RuntimeError("Flash opened a box of its own (an error or a question); it was left alone")
        self.gw.Game.shot(self, path)

    def alive(self): return self.p.poll() is None
    def close(self, polite=False):
        if self.alive() and polite:
            for h in self.windows(): self.gw.u.PostMessageW(W.HWND(h), 0x10, 0, 0)
            try: self.p.wait(5)
            except subprocess.TimeoutExpired: pass
        if self.alive(): self.p.kill()
        self.p.wait()

def port(folder, save, exe, extra):
    import gamewin
    if exe: gamewin.exe = pathlib.Path(exe).resolve()
    port_save(folder/"save", save)
    g = gamewin.Game(folder, BBR_NOINTRO="1", BBR_MONEY_BUTTON="1", **extra)   # money button: the shop and advert box as in Flash
    if not g.ready(150): g.close(); raise RuntimeError("the build showed no picture")
    gamewin.u.SetWindowTextW(W.HWND(g.window()), "TEST - answer key, Windows build")
    time.sleep(3)
    return g

def look(g, folder):
    from PIL import Image
    g.shot(folder/"look.png")
    return Image.open(folder/"look.png").convert("RGB")

def button(im, x, y):   # is there a blue button here?
    px = [im.getpixel((i, j)) for i in range(x - 30, x + 31, 4) for j in range(y - 16, y + 17, 4)]
    return sum(all(abs(a - b) <= 35 for a, b in zip(p, BLUE, strict=True)) for p in px) > len(px) // 4

def fly(g, folder, limit=240):   # click (throw or slam) until the missions board or the results are up
    end = time.time() + limit
    while time.time() < end and g.alive():
        im = look(g, folder)
        if button(im, 358, 424) or (button(im, 517, 412) and button(im, 627, 410)): return
        for x, y in ((229, 78), (634, 91)):   # the two help boxes
            if button(im, x, y): g.click(x, y); break
        else: g.click(360, 300)
        time.sleep(.6)
    raise RuntimeError("the flight never ended")

def run(g, steps, pictures, folder):
    changed = None
    for step in steps:
        if step[0] == "wait": time.sleep(step[1])
        elif step[0] == "fly": fly(g, folder); time.sleep(2)
        elif step[0] == "click":
            if changed is None: changed = look(g, folder)
            g.click(step[1], step[2])
        else:
            name, kind = step[1], step[2]
            for n in range(FRAMES if kind != "still" else 1):
                g.shot(pictures/f"{name}__{n}.png"); time.sleep(GAP)
            if name in CROPS:
                from PIL import Image
                for f in pictures.glob(f"{name}__*.png"): Image.open(f).crop(CROPS[name]).save(f)
            elif changed is not None:   # the first click must have done something, or clicks do not arrive
                if look(g, folder).tobytes() == changed.tobytes(): raise RuntimeError("the first click changed nothing")
                changed = False
            print(f"took {name}", flush=True)

def seconds(steps, side):
    s = (3 + 6 + 3) if side == "flash" else 9
    for step in steps:
        if step[0] == "wait": s += step[1]
        elif step[0] == "click": s += .25
        elif step[0] == "fly": s += FLY + 2
        else: s += (FRAMES if step[2] != "still" else 1) * (GAP + .05)
    return s

def plan(sessions):
    n = 0
    for name, save, steps in sessions:
        print(f"session {name} (save: {save}), about {seconds(steps, 'flash'):.0f} s in Flash, {seconds(steps, 'port'):.0f} s in the build")
        at = []
        for step in steps:
            if step[0] == "click": at.append(f"{step[1]},{step[2]}")
            elif step[0] == "fly": at.append("fly")
            elif step[0] == "shot":
                n += 1; print(f"  {step[1]:22} {step[2]:7} after {' '.join(at) or 'the start'}"); at = []
    f, p = (sum(seconds(s[2], side) for s in sessions) for side in ("flash", "port"))
    print(f"{n} screens; estimated {f:.0f} s Flash, {p:.0f} s build, {f + p:.0f} s both ({FLY} s guessed per flight)")
    print("not covered: " + NOT_COVERED)

def main():
    a = sys.argv[1:]
    def opt(flag, d=None):
        if flag not in a: return d
        v = a.pop(a.index(flag) + 1); a.remove(flag); return v
    exe, out, only = opt("--exe"), opt("--out"), opt("--only")
    flags = {x for x in a if x.startswith("--")}; extra = dict(x.split("=", 1) for x in a if x not in flags)
    if flags - {"--list", "--port", "--both"}: sys.exit(__doc__)
    sessions = SESSIONS
    if only:
        want = set(only.split(","))
        sessions = [s for s in SESSIONS if want & ({s[0]} | {x[1] for x in s[2] if x[0] == "shot"})]
        if not sessions: sys.exit(f"ERROR flash: no screen called {only}")
    if "--list" in flags: return plan(sessions)
    sides = ["flash", "port"] if "--both" in flags else ["port"] if "--port" in flags else ["flash"]
    if "flash" in sides and not PLAYER.is_file(): sys.exit(f"ERROR flash: no {PLAYER}")
    sys.path.insert(0, str(ROOT/"tools"))
    import guard
    minutes = round(sum(seconds(s[2], side) for side in sides for s in sessions) / 60 + .5)
    guard.heavy("answer-key pictures", 0.3); guard.screen(f"answer-key pictures ({' and '.join(sides)})", minutes)
    bad, stamp = 0, time.strftime("%m%d%H%M%S")
    for side in sides:   # one at a time: two games on one graphics chip freeze it
        pictures = OUT/(out if out and side == "port" else side); pictures.mkdir(parents=True, exist_ok=True)
        for i, (name, save, steps) in enumerate(sessions):
            folder, g = OUT/"run"/f"{stamp}{side[0]}{i}", None
            try:
                g = Flash(folder, save) if side == "flash" else port(folder, save, exe, extra)
                run(g, steps, pictures, folder)
                print(f"PASS {side} {name}", flush=True)
            except Exception as e:   # one session failing says nothing about the next
                bad += 1; print(f"ERROR {side} {name}: {e}", flush=True)
            finally:
                if g: g.close()
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()
