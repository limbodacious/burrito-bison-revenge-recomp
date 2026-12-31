"""Is any picture painted with fewer dots than the screen shows? One line per check: PASS name, or ERROR name: reason.
usage: python -I tools/art_check.py [log.txt from a run with BBR_BAKE_LOG=1 BBR_ART_LOG=1] [--height 1080]
       python -I tools/art_check.py --old      the rule of before Dec 30, 2026: has to end in ERROR
Without a log it goes by game.swf, the exported scripts, tools/patch_bake.py and tools/patch_paper.py alone; it starts
nothing. The stage is 480 units high, so a screen of 1080 rows needs 2.25 dots per unit. Reads the player's own game
files and writes none; only sizes and class names are printed."""
import math, pathlib, re, struct, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import swf_art
from swf_art import tags

args, OLD, HIGH = sys.argv[1:], "--old" in sys.argv, 1080
if "--height" in args: k = args.index("--height"); HIGH = int(args[k + 1]); del args[k:k + 2]
LOG = next((a for a in args if a[0] != "-"), None)
NEED, bad = HIGH / 480, 0
SCRIPTS = ROOT / "game-export/code/scripts"
LIVE = {1249, 1245}   # shown as live clips above their own picture (bbr_bake_hidden)

def say(name, wrong=(), note=""):
    global bad
    wrong = list(wrong)
    if wrong: bad += 1
    print(f"ERROR {name}: {'; '.join(wrong)}" if wrong else f"PASS {name}" + (f" ({note})" if note else ""), flush=True)

# --- game.swf ---------------------------------------------------------------
class Spy(swf_art.Bits):   # notes every picture fill of the shape that is being read
    fills, last, read = [], None, None
    def byte(s): Spy.last = v = super().byte(); return v
    def word(s):
        if Spy.read is not None: v, Spy.read = Spy.read, None; return v
        return super().word()
    def matrix(s):   # the file has the picture's number first, then its matrix; swf_art asks for them the other way round
        if Spy.last not in (0x40, 0x41, 0x42, 0x43): return super().matrix()
        Spy.last = None; i = super().word(); m = super().matrix()
        Spy.read = i; Spy.fills.append((i, m)); return m
class Movie(swf_art.Movie):
    def __init__(s, raw):
        super().__init__(raw)
        d = s.d; s.start = 8 + (5 + 4 * (d[8] >> 3) + 7) // 8 + 4
        s.box, s.names, s.stored, s.kept = {}, {}, {}, {}
        def rect(p, second=False):
            b = swf_art.Bits(d, p); n = b.u(5); r = [b.i(n) for _ in range(4)]; b.align()
            return rect(b.p // 8) if second else (r[0], r[2], r[1], r[3])
        for t, p, n in tags(d, s.start, len(d)):
            i = struct.unpack_from("<H", d, p)[0] if n >= 2 else 0
            if t in (2, 22, 32, 11, 33, 37, 46, 84): s.box[i] = rect(p + 2)
            elif t == 83: s.box[i] = rect(p + 2, True)
            elif t in (6, 21, 35, 90, 20, 36): s.stored[i] = (t, p, n)
            elif t == 76:
                q = p + 2
                for _ in range(i): c, = struct.unpack_from("<H", d, q); e = d.index(b"\0", q + 2); s.names[d[q + 2:e].decode()] = c; q = e + 1
    def frames(s, i, at=None):
        """The display list of every frame: {depth: (character, matrix)}."""
        if i in s.kept: return s.kept[i]
        d, L, out = s.d, {}, []
        for t, q, n in tags(d, *(at or s.sprites[i])):
            if t == 0: break
            if t == 1: out.append(dict(L))
            elif t in (26, 70):
                f = d[q]; f2 = d[q + 1] if t == 70 else 0; q += 1 + (t == 70)
                dep, = struct.unpack_from("<H", d, q); q += 2
                if f2 & 8 or f2 & 16 and f & 2: q = d.index(b"\0", q) + 1
                ch, m = L.get(dep, (None, (1, 0, 0, 1, 0, 0)))
                if f & 2: ch, = struct.unpack_from("<H", d, q); q += 2
                if f & 4: m = swf_art.Bits(d, q).matrix()
                L[dep] = (ch, m)
            elif t in (28, 5): L.pop(struct.unpack_from("<H", d, q + (2 if t == 5 else 0))[0], None)
        s.kept[i] = out; return out
    def size(s, i, k=0, top=True):
        if i in s.box: return s.box[i]
        fr = s.frames(i) if i in s.sprites else None
        if not fr: return None
        o = None
        for ch, m in fr[k % len(fr)].values():
            r = s.size(ch, k if top else 0, False) if ch is not None else None
            if r is None: continue
            P = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x in (r[0], r[2]) for y in (r[1], r[3])]
            q = min(x for x, _ in P), min(y for _, y in P), max(x for x, _ in P), max(y for _, y in P)
            o = q if o is None else (min(o[0], q[0]), min(o[1], q[1]), max(o[2], q[2]), max(o[3], q[3]))
        return o

mov = Movie((ROOT / "game.swf").read_bytes())

# --- the pictures the game makes of its clips --------------------------------
parent, text = {}, {}
for f in SCRIPTS.rglob("*.as"):
    text[f.relative_to(SCRIPTS).as_posix()] = s = f.read_text(encoding="utf-8", errors="replace")
    g = re.search(r"class (\w+)(?: extends ([\w.]+))?", s)
    if g: parent[g[1]] = (g[2] or "").split(".")[-1]
def baked(c):
    seen = set()
    while c in parent and c not in seen:
        if c in ("AvatarizedPhysicalBeign", "BasicBreakableStand", "BasicCurrency", "VisualAsset"): return True
        seen.add(c); c = parent[c]
clips = []   # (class, id, [(w, h) of each picture])
for name, i in mov.names.items():
    c = re.split(r"[.:]", name)[-1]
    if not baked(c) or i not in mov.sprites: continue
    r = [mov.size(i, max(0, k - 1)) for k in range(len(mov.frames(i)) + 1)]
    clips.append((c, i, [((b[2] - b[0]) / 20, (b[3] - b[1]) / 20) for b in r if b]))
say("clips found", [] if len(clips) >= 30 else [f"only {len(clips)} classes that turn into pictures; 35 are known"], f"{len(clips)} classes, {sum(len(p) for *_, p in clips)} pictures")

src = (ROOT / "tools/patch_bake.py").read_text(encoding="utf-8")
def number(n): g = re.search(rf"#define {n} ([\d.]+)", src); return float(g[1]) if g else 0.0
LEAST, ALL, SIDE = number("BAKE_LEAST"), number("BAKE_ALL"), number("BAKE_SIDE")
def rule(w, h, i, ram=8192):
    """The dots per unit a picture gets, as in patch_bake.py; None = drawn live."""
    side = max(w, h)
    if OLD:
        d = 2.0
        if side * d > 1024: d = max(1024 / side, 1.625); d = min(d, 4095 / w, 2019 / h)
        d = math.floor(d * 8) / 8
        return d if d >= 1.25 else 1.0
    if i in LIVE: return None
    want, room = max(LEAST, math.ceil(NEED * 8) / 8), min(1024, max(256, ram / 16))
    while want > LEAST and ALL * (want * want - 1) > room: want -= .125
    return min(want, math.floor(SIDE / side * 8) / 8)
few, live = [], 0
for c, i, pics in clips:
    got = [(rule(w, h, i), w, h) for w, h in pics if w >= 1 and h >= 1]
    live += sum(g[0] is None for g in got)
    low = [g for g in got if g[0] is not None and g[0] < NEED]
    if low: d, w, h = min(low); few.append(f"{c} {w:.0f} x {h:.0f} gets {d:g} ({len(low)} of {len(got)} pictures)")
say(f"clip pictures at {HIGH} rows, 8 GB of memory", few and [f"needs {NEED:g}", *few], f"all have {NEED:g} or more; {live} are drawn live instead")
if not OLD:
    whole = sum(w * h * 4 / 2 ** 20 for _, i, pics in clips if i not in LIVE for w, h in pics)
    say("room for every picture", [f"they are {whole:.1f} MB at stage size, BAKE_ALL says {ALL:g}: raise it in tools/patch_bake.py"] if whole > ALL else [],
        f"{whole:.1f} of {ALL:g} MB at stage size, {whole * LEAST ** 2:.0f} MB at {LEAST:g}")
    say("1080 rows always fit", [f"{ALL * (LEAST ** 2 - 1):.0f} MB on top, and the least room is 256"] if ALL * (LEAST ** 2 - 1) > 256 or LEAST < 2.25 else [])

# --- nothing else in the game makes pictures ---------------------------------
KNOWN = {"display/avatarizer/Bitmapifier.as": "the pictures above", "display/scrollingEngine/ClipBasedRenderDisplay.as": "never made, see below",
         "display/scrollingEngine/TiledRenderDisplay.as": "never made, see below", "Playtomic/PlayerLevels.as": "never made, see below",
         "Playtomic/PlayerLevel.as": "an online level's thumbnail", "GamerSafe.as": "loads its online part", "Main.as": "loads the sounds"}
MAKES = re.compile(r"new BitmapData\(|\.copyPixels\(|\.applyFilter\(|cacheAsBitmap\s*=|\.rotation[XYZ]\s*=|\.loadBytes\(")
say("scripts that make pictures", [f"{f} is new" for f, s in sorted(text.items()) if MAKES.search(s) and f not in KNOWN], f"{len(KNOWN)} known files")
used = [f"{f}: {g[0]}" for f, s in text.items() for g in re.finditer(r"registerEnvironement\([^;]*;|new (?:BackgroundAnimClip|PlayerLevels)\(", s)
        if f != "display/scrollingEngine/EnvironementDisplay.as"   # makes it for the two RenderDisplays alone
        and "function" not in s[s.rfind("\n", 0, g.start()):g.start()] and not re.search(r",\s*false\s*,", g[0])]
say("unused picture makers stay unused", used)

# --- the pictures stored inside the game and the intro ------------------------
swf_art.Bits = Spy
log = pathlib.Path(LOG).read_text(encoding="utf-8", errors="replace") if LOG else ""
larger = {int(i): (int(w), int(h), int(u)) for i, w, h, u in re.findall(r"art: picture (\d+), (\d+) x (\d+), (\d+) times larger", log)}
paper = (ROOT / "tools/patch_paper.py").read_text(encoding="utf-8")
flat, photo = (int(g[1]) if g else 1 for g in (re.search(r"int up = (\d)", paper), re.search(r"bbr_art_photo\(px.*?up = (\d)", paper)))
only_game = "avm2_generated_bitmap_count < 32" in paper   # the loop then ends before the intro's pictures
wide = {int(i) for i in re.findall(r"\{ (\d+), BBR_W_STRETCH \}", (ROOT / "tools/patch_wide.py").read_text(encoding="utf-8"))}
def stored(m, base, first):
    """[(dots per unit, picture, shape, times larger, scale)] at the largest each picture is shown; first = its number in the log."""
    scale, dots = {}, {}
    grow = lambda q: max(math.hypot(q[0], q[1]), math.hypot(q[2], q[3]))
    def placed(i, k, depth=0):
        if k <= scale.get(i, 0) * 1.0001 or depth > 20: return
        scale[i] = k
        for ch, q in {v for fr in m.frames(i) for v in fr.values() if v[0] is not None} if i in m.sprites else (): placed(ch, k * grow(q), depth + 1)
    for ch, q in {v for fr in m.frames(-1, (m.start, len(m.d))) for v in fr.values() if v[0] is not None}: placed(ch, grow(q))
    inside = {ch for i in m.sprites for fr in m.frames(i) for ch, _ in fr.values()}
    for i in {*m.sprites, *m.shapes}:
        if i in m.names.values() or i not in inside: placed(i, 1.0)
    order = list(m.stored)
    for i in m.shapes:
        Spy.fills = []; m.shape(i)
        for pic, q in Spy.fills:
            if pic not in m.stored: continue
            n = first + order.index(pic)
            up = 1 if OLD or base and only_game and not larger else larger[n][2] if n in larger else 1 if larger else flat if m.stored[pic][0] in (20, 36) else photo
            k = scale.get(i, 1.0) * (16 / 9 / 1.5 if base + i in wide else 1)   # widescreen pulls it to the sides
            d = 20 / grow(q) * up / k
            if d < dots.get(pic, (1e9,))[0]: dots[pic] = (d, pic, i, up, k)
    return sorted(dots.values(), key=lambda v: v[1])
say("larger pictures keep their size on screen", ["tools/patch_paper.py changes shape_data and uninv_mat_data, but with the intro joined on copies of them are drawn (app->shape_data, app->uninv_mat_data)"]
    if "(uint32_t (*)[4]) shape_data;" in paper else [])
first = 0
for f, m, base in (("game", mov, 0), ("intro", ROOT / "build/movies/intro.swf", 4000), ("sounds", ROOT / "build/movies/sounds.swf", 2000)):
    if base:
        if not m.exists(): say(f"stored pictures of {f}.swf", ["the file is not there, build first"]); continue
        m = Movie(m.read_bytes())
    got = stored(m, base, first); first += len(m.stored)
    unused = set(m.stored) - {v[1] for v in got}
    say(f"stored pictures of {f}.swf at {HIGH} rows", [f"picture {p} in shape {i} has {d:.2f} dots per unit, needs {NEED:g} (made {up} times larger, shown at scale {k:.2f})"
        for d, p, i, up, k in got if d < NEED - .005] + [f"picture {p} is in no shape, look where it is shown" for p in unused], f"{len(got)} pictures" + (f", least {min(got)[0]:.2f}" if got else ""))

# --- what is built ------------------------------------------------------------
if not OLD:
    c80, bmp = ROOT / "build/game/RecompiledABC/abc80_methods.c", ROOT / "build/win/patched/avm2_bitmap.c"
    want = src[src.index("RUN = r'''") + 10:]; want = want[:want.index("'''")]
    say("the build has this rule", [w for w, ok in (("abc80 has no BBR-HIDDEN, run tools/patch_game.py", c80.exists() and "BBR-HIDDEN" in c80.read_text(encoding="utf-8")),
        ("build/win/patched/avm2_bitmap.c is of another tools/patch_bake.py, build again", bmp.exists() and want in bmp.read_text(encoding="utf-8"))) if not ok])

# --- a real run ----------------------------------------------------------------
if LOG:
    got = [(float(d), int(w), int(h)) for w, h, d in re.findall(r"\[bake\] (\d+) x (\d+) at ([\d.]+)", log)]
    say("run: pictures seen", [f"only {len(got)} [bake] lines: BBR_BAKE_LOG=1, and play into a level"] if len(got) < 20 else [], f"{len(got)}")
    low = sorted({(d, w, h) for d, w, h in got if d < NEED})
    say(f"run: every picture has {NEED:g}", [f"{w} x {h} got {d:g}" for d, w, h in low])
    say("run: none was given up", sorted(set(re.findall(r"\[bake\] (.*(?:left alone|stay at normal size|too large|more pictures than).*)", log))))
    g = re.search(r"\[bake\] screen needs ([\d.]+), pictures get ([\d.]+)", log)
    say("run: as many dots as this PC's largest screen", ["no '[bake] screen needs' line"] if not g else [f"needs {g[1]}, got {g[2]}"] if float(g[2]) < float(g[1]) else [], g and f"{g[2]} of {g[1]}")
    say("run: stored pictures seen", [f"{len(larger)} 'art:' lines, {first} pictures are stored: BBR_ART_LOG=1, and the intro's have to be in it"] if len(larger) != first else [], f"{first}")
else: print("(no log given: a real run is not proven)")
print("ERROR" if bad else "PASS", f"art_check: {bad} of the checks failed" if bad else "art_check")
sys.exit(bad > 0)
