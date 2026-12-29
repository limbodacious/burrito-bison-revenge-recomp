"""Move the giant tables of a generated draws.c into raw .bin files.
usage: python -I tables_to_binary.py draws.c OUT_DIR
Writes OUT_DIR/draws.c (without those tables), <table>.bin and big_tables.S."""
import re, sys, pathlib
from array import array

BIG = {"shape_data", "path_data", "transform_data"}
HEAD = re.compile(r"^(u32|float) (\w+)\[(\d+)\]\[(\d+)\] =\s*$")

def main(src, out):
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    asm, seen = [], set()
    with open(src, encoding="latin-1") as f, open(out / "draws.c", "w", encoding="latin-1", newline="\n") as g:
        for line in f:
            m = HEAD.match(line)
            if not (m and m[2] in BIG):
                g.write(line); continue
            typ, name, rows, cols = m[1], m[2], int(m[3]), int(m[4])
            if name in seen or next(f).strip() != "{": raise ValueError(f"Invalid table {name}")
            seen.add(name)
            # Stream complete lines. The largest table alone is over 110 MiB.
            def flush(lines, target):
                toks = "".join(lines).translate(TR).split()
                if typ == "u32": vals = array("I", (int(t, 0) for t in toks))
                else: vals = array("f", (float(t.rstrip("fF")) for t in toks))
                if vals.itemsize != 4: raise ValueError("Requires 32-bit table elements")
                vals.tofile(target)
                lines.clear()
            with open(out / f"{name}.bin", "wb") as b:
                buf = []
                for line in f:
                    if line.startswith("};"): break
                    buf.append(line)
                    if len(buf) >= 8192: flush(buf, b)
                else: raise ValueError(f"Unterminated table {name}")
                flush(buf, b)
                size = b.tell()
                if size != 4 * rows * cols: raise ValueError(f"Wrong size for {name}")
            asm.append(f'\t.section .data.{name},"",@\n\t.globl {name}\n\t.p2align 4\n\t.type {name},@object\n'
                       f'{name}:\n\t.incbin "{name}.bin"\n\t.size {name}, {size}\n')
            print(name, rows, "x", cols, size, "bytes")
    if len(asm) != len(BIG): raise ValueError("Missing drawing tables")
    (out / "big_tables.S").write_text("\n".join(asm), newline="\n")

TR = str.maketrans("{},", "   ")
main(sys.argv[1], sys.argv[2])
