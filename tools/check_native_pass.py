"""Check a private conversion without building. python -I tools/check_native_pass.py build/native/converted-...
Compares source bytes and stack operations, not the running game.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_pass as converter


def check_rules():
    integer = "\tstk[sp++] = avm2_integer(7);\n"
    number = "\tstk[sp++] = avm2_number(act->file->data->doubles[1]);\n"
    cases = 0
    for name, op in converter.SYMBOL.items():
        call = f"\tsp--; stk[sp - 1] = avm2_op_{name}(act, stk[sp - 1], stk[sp]);\n"
        guarded = call.replace("avm2_op_add(", "avm2_op_add_fast(")
        for a in (integer, number):
            for b in (integer, number):
                lines = [a, "\t// 7: PushInt 7\n", b, call]
                result = list(converter.specialize(lines, Counter()))
                assert result[:-1] == lines[:-1]
                if op == "+" and a == b == integer:
                    assert result[-1] == guarded
                else:
                    left = "(double) stk[sp - 1].u.i" if a == integer else "stk[sp - 1].u.d"
                    right = "(double) stk[sp].u.i" if b == integer else "stk[sp].u.d"
                    assert result[-1] == f"\tsp--; stk[sp - 1] = avm2_number({left} {op} {right});\n"
                cases += 1
        for barrier in ("target:\n", "\tif (sp) goto target;\n", "#endif\n",
                        "\tstk[sp - 1] = loc[0];\n", "\tpatched();\n"):
            lines = [number, barrier, integer, call]
            assert list(converter.specialize(lines, Counter())) == lines[:-1] + [guarded]
            cases += 1
    return cases


def check_output(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    files = manifest["files"]
    assert set(files) == {p.name for p in converter.SOURCE.glob("abc*_methods*.c")}
    assert {p.name for p in folder.glob("*.c")} == {n for n,v in files.items() if v["rules"]}
    total = Counter()
    for name, item in files.items():
        before = converter.SOURCE / name
        after = folder / name if item["rules"] else before
        with before.open("rb") as a, after.open("rb") as b:
            assert hashlib.file_digest(a, "sha256").hexdigest() == item["source"]
            assert hashlib.file_digest(b, "sha256").hexdigest() == item["output"]
        if before == after:
            continue
        changes = Counter()
        stack = []
        with before.open(encoding="latin1", newline="") as a, after.open(encoding="latin1", newline="") as b:
            for old, new in zip(a, b, strict=True):
                if old.startswith("\t// "):
                    assert old == new
                    continue
                call = re.fullmatch(r"\tsp--; stk\[sp - 1\] = avm2_op_(\w+)\(act, stk\[sp - 1\], stk\[sp\]\);", old.rstrip())
                if call:
                    op = call[1].removesuffix("_fast")
                    right = stack.pop() if stack else None
                    left = stack.pop() if stack else None
                    numeric = op in ("multiply","subtract","divide")
                    if old != new:
                        if new == old.replace("avm2_op_add(", "avm2_op_add_fast("):
                            changes["guarded_add"] += 1
                        else:
                            assert left and right and (numeric or (op == "add" and "d" in (left,right)))
                            symbol = dict(multiply="*", subtract="-", divide="/", add="+")[op]
                            def read(slot, tag):
                                return ("(double) " if tag == "i" else "") + slot + ".u." + tag
                            expr = read("stk[sp - 1]",left) + " " + symbol + " " + read("stk[sp]",right)
                            assert new.rstrip() == "\tsp--; stk[sp - 1] = avm2_number(" + expr + ");"
                            numeric = True
                            changes["native_"+op] += 1
                    stack.append("d" if numeric else None)
                else:
                    assert old == new
                    if old.startswith("\tstk[sp++] = avm2_integer("):
                        stack.append("i")
                    elif old.startswith("\tstk[sp++] = avm2_number("):
                        stack.append("d")
                    else:
                        stack.clear()
        assert changes == item["rules"], name
        total.update(changes)
    assert total == manifest["rules"]
    return sum(total.values())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    print(f"PASS native arithmetic {check_rules()} rule cases, {check_output(Path(sys.argv[1]))} edits")
