"""Specialize generated arithmetic. python -I tools/native_pass.py [--emit]

Read patched method files line by line. Emit only changed copies into a new
ignored directory. Never point the working build at them during conversion.
Use the port's -ffp-contract=off. Validate with tools/check_native_pass.py.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/game/RecompiledABC"
PRIVATE = ROOT / "build/native"
CALL = re.compile(r"\b(avm2_op_\w+)\(")
COMMENT = re.compile(r"\t// \d+: [^\r\n]+")
INTEGER = re.compile(r"\tstk\[sp\+\+\] = avm2_integer\((-?\d+)\);")
DOUBLE = re.compile(r"\tstk\[sp\+\+\] = avm2_number\(act->file->data->doubles\[\d+\]\);")
SYMBOL = {"multiply_fast": "*", "divide_fast": "/", "subtract_fast": "-",
          "add": "+", "add_fast": "+"}
BINARY = {f"\tsp--; stk[sp - 1] = avm2_op_{name}(act, stk[sp - 1], stk[sp]);": name
          for name in SYMBOL}


def operand(slot, kind):
    return f"(double) {slot}.u.i" if kind == "int" else f"{slot}.u.d"


def specialize(lines, counts):
    """Track the known suffix of the operand stack. A label, branch, patch,
    property operation or unfamiliar statement invalidates the entire suffix.
    A numeric result is valid even when its inputs required object coercion.
    """
    known = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        newline = raw[len(line):]
        if COMMENT.fullmatch(line):
            yield raw
            continue
        operation = BINARY.get(line)
        if operation:
            right = known.pop() if known else None
            left = known.pop() if known else None
            addition = SYMBOL[operation] == "+"
            # int + int must retain the integer tag until signed overflow.
            plain = left and right and (not addition or "double" in (left, right))
            if plain:
                a = operand("stk[sp - 1]", left)
                b = operand("stk[sp]", right)
                line = f"\tsp--; stk[sp - 1] = avm2_number({a} {SYMBOL[operation]} {b});"
                counts["native_" + operation.removesuffix("_fast")] += 1
            elif operation == "add":
                line = line.replace("avm2_op_add(", "avm2_op_add_fast(")
                counts["guarded_add"] += 1
            known.append("double" if plain or not addition else None)
        elif DOUBLE.fullmatch(line):
            known.append("double")
        elif INTEGER.fullmatch(line):
            known.append("int")
        else:
            known.clear()
        yield line + newline


def convert(source, destination):
    counts, dependencies = Counter(), Counter()
    original, converted = hashlib.sha256(), hashlib.sha256()

    def observe(stream):
        for line in stream:
            original.update(line.encode("latin1"))
            dependencies.update(CALL.findall(line.partition("//")[0]))
            yield line

    with source.open(encoding="latin1", newline="") as stream:
        for line in specialize(observe(stream), counts):
            converted.update(line.encode("latin1"))
    if counts and destination:
        # A second streaming pass keeps memory bounded without copying
        # unchanged files. A concurrent source change invalidates the output.
        check = hashlib.sha256()
        with source.open(encoding="latin1", newline="") as stream, \
                (destination / source.name).open("xb") as target:
            for line in specialize(stream, Counter()):
                data = line.encode("latin1")
                check.update(data)
                target.write(data)
        if check.digest() != converted.digest():
            raise RuntimeError(f"source changed during conversion: {source.name}")
    return dict(source=original.hexdigest(), output=converted.hexdigest(),
                rules=counts, calls=dependencies)


def run(emit=False):
    files = sorted(SOURCE.glob("abc*_methods*.c"))
    if not files:
        raise RuntimeError("missing generated methods in build/game/RecompiledABC")
    destination = None
    if emit:
        PRIVATE.mkdir(exist_ok=True)
        destination = PRIVATE / ("converted-" + uuid.uuid4().hex[:12])
        destination.mkdir()
    results = {f.name: convert(f, destination) for f in files}
    counts, calls = Counter(), Counter()
    for item in results.values():
        counts.update(item["rules"])
        calls.update(item["calls"])
    if destination:
        with (destination / "manifest.json").open("x", encoding="utf8") as out:
            json.dump(dict(files=results, rules=counts, calls=calls), out, indent=2)
    changed = sum(bool(item["rules"]) for item in results.values())
    print(f"PASS arithmetic scan {len(files)} files, {changed} changed, "
          f"{dict(counts)}, most common dependencies {calls.most_common(3)}"
          + (f", {destination.relative_to(ROOT)}" if destination else ""))
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit", action="store_true")
    run(parser.parse_args().emit)
