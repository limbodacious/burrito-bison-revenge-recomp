"""Flash against the Windows build, screen by screen, from tools/flash_pictures.py.
usage: python -I tools/compare_pictures.py [flash folder] [build folder]     python -I tools/compare_pictures.py --selftest
One line per screen: `PASS name`, `ERROR name: reason`, or `LOOK name` for a random scene that only eyes can judge.
A moving screen passes if any of its pictures is close to any of the other side's. The page with all pairs is
build/win/answer-key/index.html. Opens no window."""
import html, pathlib, sys
from PIL import Image, ImageChops, ImageDraw, ImageFilter
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT/"build/win/answer-key"
# Flash and the build round edges their own way, so a little blur, then only clear differences count.
# Estimates until real pairs have been seen; tighten or loosen them on those, not on a failing screen alone.
OVER, TILE, TILE_MAX, ALL_MAX = 48, 24, .12, .015

def differences(a, b):
    """(share of pixels that differ, worst share in one small square, box of the differences, mask)"""
    blur = ImageFilter.GaussianBlur(1)
    d = ImageChops.difference(a.filter(blur), b.filter(blur)).split()
    mask = ImageChops.lighter(ImageChops.lighter(d[0], d[1]), d[2]).point(lambda v: 255 if v > OVER else 0)
    share = lambda m: m.histogram()[255] / (m.width * m.height)
    worst = max(share(mask.crop((x, y, min(x + TILE, a.width), min(y + TILE, a.height))))
                for x in range(0, a.width, TILE) for y in range(0, a.height, TILE))
    return share(mask), worst, mask.getbbox(), mask

def one_colour(im): return all(hi - lo < 12 for lo, hi in im.getextrema())

def judge(flash, build):
    """Lists of pictures of one screen -> (reason or '', score text, the closest pair and its mask)."""
    if not flash or not build: return f"no picture from {'Flash' if not flash else 'the build'}", "", None
    black = [n for n, s in (("Flash", flash), ("the build", build)) if all(map(one_colour, s))]
    if black: return f"{' and '.join(black)} shows one colour only", "", (flash[0], build[0], None)
    if flash[0].size != build[0].size:
        return "size {0}x{1} in Flash, {2}x{3} in the build".format(*flash[0].size, *build[0].size), "", (flash[0], build[0], None)
    best = min(((differences(a, b), a, b) for a in flash for b in build), key=lambda t: (t[0][1], t[0][0]))
    (share, worst, box, mask), a, b = best
    score = f"{share:.2%} of pixels, worst square {worst:.0%}"
    why = f"differs ({score}) within {box}" if share > ALL_MAX or worst > TILE_MAX else ""
    return why, score, (a, b, mask)

def load(folder):
    screens = {}
    for f in sorted(folder.glob("*__*.png")):
        screens.setdefault(f.name.split("__")[0], []).append(Image.open(f).convert("RGB"))
    return screens

def compare(flash_dir, build_dir, out=None):
    sys.path.insert(0, str(ROOT/"tools"))
    from flash_pictures import SESSIONS
    kinds = {s[1]: s[2] for _, _, steps in SESSIONS for s in steps if s[0] == "shot"}
    flash, build = load(flash_dir), load(build_dir)
    if not flash and not build: print(f"ERROR compare: no pictures in {flash_dir} or {build_dir}"); return 1
    names = list(dict.fromkeys([*kinds, *sorted({*flash, *build})]))
    bad, rows = 0, []
    if out: (out/"page").mkdir(parents=True, exist_ok=True)
    for name in names:
        why, score, pair = judge(flash.get(name, []), build.get(name, []))
        if kinds.get(name) == "loose" and pair and pair[2] is not None: line = f"LOOK {name}: random scene ({score})"
        else: line = f"ERROR {name}: {why}" if why else f"PASS {name}"; bad += bool(why)
        print(line)
        if not out: continue
        cells = ""
        if pair:
            a, b, mask = pair
            marked = b.copy()
            if mask is not None: marked.paste((255, 0, 255), mask=mask)
            for tag, im in (("Flash", a), ("build", b), ("differences", marked)):
                f = f"page/{name}-{tag}.png"; im.save(out/f); cells += f'<figure><img src="{f}"><figcaption>{tag}</figcaption></figure>'
        rows.append((line.startswith("PASS"), f'<h2 class="{line.split()[0]}">{html.escape(line)}</h2><div>{cells}</div>'))
    if out:
        rows.sort(key=lambda r: r[0])   # what needs looking at first
        (out/"index.html").write_text("<!doctype html><meta charset=utf-8><title>Flash and Windows build</title><style>body{font:14px sans-serif;"
            "background:#222;color:#eee}div{display:flex;gap:8px;flex-wrap:wrap}figure{margin:0}img{max-width:32vw}h2{font-size:15px}"
            ".ERROR{color:#f77}.PASS{color:#7d7}.LOOK{color:#fd7}</style>" + "".join(r[1] for r in rows), encoding="utf-8")
        print(f"{bad} of {len(names)} screens differ or are missing; page: {out/'index.html'}")
    return 1 if bad else 0

def selftest():   # made-up pictures: the judge has to pass a same pair and fail each broken one
    def scene(dx=0):
        im = Image.new("RGB", (720, 480), (36, 11, 77)); d = ImageDraw.Draw(im)
        d.rectangle((60, 40, 660, 440), fill=(230, 220, 200)); d.ellipse((90, 300, 190, 400), fill=(25, 172, 245))
        for i, line in enumerate(("SQUASH A TOTAL OF 75 GUMMIES", "BREAK THE GIANT DOOR", "REWARD 1,500")):
            d.text((150 + dx, 100 + 50 * i), line, fill=(20, 20, 20), font_size=24)
        return im
    good = scene()
    grain = good.point(lambda v: min(255, v + 3))   # a rounding difference, everywhere
    scaled = Image.new("RGB", good.size, (36, 11, 77)); scaled.paste(good.resize((698, 466)), (11, 7))
    cases = [("same", grain, True), ("shifted text", scene(4), False), ("black", Image.new("RGB", good.size), False),
             ("scaled", scaled, False), ("other size", good.resize((1440, 960)), False), ("missing", None, False)]
    bad = 0
    for name, other, want in cases:
        why = judge([good], [other] if other else [])[0]
        ok = (why == "") == want; bad += not ok
        print(f"PASS selftest {name}: {why or 'same'}" if ok else f"ERROR selftest {name}: {why or 'passed, and it should not'}")
    moving = judge([good, scene(4)], [scene(4)])[0]
    bad += bool(moving); print("PASS selftest nearest frame" if not moving else f"ERROR selftest nearest frame: {moving}")
    return 1 if bad else 0

if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]: sys.exit(selftest())
    sys.exit(compare(pathlib.Path(a[0]) if a else OUT/"flash", pathlib.Path(a[1]) if len(a) > 1 else OUT/"port", OUT))
