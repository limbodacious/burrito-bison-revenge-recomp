"""Lifts the smaller art tables (pictures, fonts, colours, text, the intro's shapes) out of the converted C.
Each converted file's tables become one block, and a table is a name for a place in it. The program only reserves the
blocks; their bytes go to game-data with the big tables. The rows let a player's PC build the same blocks itself.
Used by build_win.py."""
import array, json, pathlib, re, sys

# what C text each table is read from; the intro's names get jb_ in front, as gen_movies.py does
DRAWS = re.compile(r"(?ms)^(u8|u16|u32|s32|float|unsigned char) (\w+)((?:\[\d+\])*(?:\[\])?) =\s*\{(.*?)\};")
TIMELINE = re.compile(r"(?ms)^static const (uint8_t|uint16_t|int16_t|uint32_t|int32_t|float) ((?:bmp|font)_\d+_\w+)\[\]((?:\[\d+\])?) = \{(.*?)\};")
KIND = {"u8": "B", "unsigned char": "B", "uint8_t": "B", "u16": "H", "uint16_t": "H", "int16_t": "h",
        "u32": "I", "uint32_t": "I", "s32": "i", "int32_t": "i", "float": "f"}
SMALL = 16   # a table of fewer bytes is a count or an empty slot, not art


def numbers(ctype, body):
    kind = KIND[ctype]
    words = body.replace("{", " ").replace("}", " ").replace(",", " ").split()
    if kind == "f":
        over = [w.split("/") for w in words]   # a colour is written 17/255.0f
        return array.array(kind, [float(a[0].rstrip("f")) / (float(a[1].rstrip("f")) if len(a) > 1 else 1) for a in over]).tobytes()
    return array.array(kind, [int(w.rstrip("u"), 0) for w in words]).tobytes()


def lift(text, prefix):
    """The text without its tables, their bytes, and a row for each: name, kind, size, place, name in the program."""
    data, rows, at = [], [], 0

    def put(name, ctype, body, symbol):
        nonlocal at
        raw = numbers(ctype, body)
        if len(raw) < SMALL: return 0
        rows.append((name, KIND[ctype], len(raw), at, symbol))
        data.append(raw + bytes(-len(raw) % 16)); at += len(data[-1])
        return len(raw)

    def draws(m):   # keeps the table's full size, which the intro's code asks for
        ctype, name, dims, body = m.groups()
        size = put(name, ctype, body, prefix + name)
        if "[]" in dims: dims = f"[{size // array.array(KIND[ctype]).itemsize}]"
        return f"extern {ctype} {name}{dims};" if size else m[0]

    def timeline(m):
        ctype, name, more, body = m.groups(); symbol = f"art_{prefix}{name}"
        return f"extern const {ctype} {symbol}[]{more};\n#define {name} {symbol}" if put(name, ctype, body, symbol) else m[0]
    text = TIMELINE.sub(timeline, DRAWS.sub(draws, text))
    return text, b"".join(data), rows


def make(block, src, c, folder, prefix=""):
    """src without its tables goes to c, the tables to folder/<block>.bin and their rows to folder/<block>.rows."""
    out = [c, folder/f"{block}.bin", folder/f"{block}.rows"]
    if not all(f.exists() and f.stat().st_mtime > max(src.stat().st_mtime, pathlib.Path(__file__).stat().st_mtime) for f in out):
        text, data, rows = lift(src.read_text(encoding="latin-1"), prefix)
        if not rows: sys.exit(f"ERROR art: no tables found in {src}")
        out[1].write_bytes(data); out[2].write_text(json.dumps(rows))
        text = re.sub(r'(?m)^#include "([^"]+)"', lambda m: f'#include "{(src.parent/m[1]).as_posix()}"' if (src.parent/m[1]).exists() else m[0], text)
        c.write_text(text, encoding="latin-1", newline="\n")
    return out[1]


def rows(f): return json.loads(f.with_suffix(".rows").read_text())


def names(files):
    """Assembler text: where each table lies in its block."""
    return "".join(f"\t.globl {s}\n\t.set {s}, {block} + {at}\n" for block, f in files.items() for _, _, _, at, s in rows(f))


def header(files):
    """C text: which table goes where, for the program's own conversion of the player's SWF."""
    out = ["// Written by tools/art.py\nstruct ArtTable { const char* name; char kind; unsigned size, at; };\n"]
    for block, f in files.items():
        out.append(f"#define {block.upper()}_SIZE {f.stat().st_size}u\nstatic const struct ArtTable {block}_tables[] = {{\n"
                   + "".join(f"\t{{ \"{n}\", '{k}', {size}u, {at}u }},\n" for n, k, size, at, _ in rows(f)) + "\t{ 0 }\n};\n")
    return "".join(out)
