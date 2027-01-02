"""python -I tools/check_native_math.py. Evaluate converted expressions with
Clang static assertions, using the installed runtime's numeric branches.
No objects, linking, player, or generated test files. Finite operands only.
"""
from collections import Counter
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_pass import ROOT, BINARY, specialize

runtime = ROOT / "build/game/runtime"
ops = (runtime / "include/avm2/avm2_ops.h").read_text(encoding="utf8")
values = (runtime / "src/avm2/avm2_value.c").read_text(encoding="utf8")
generic = (ROOT / "build/win/patched/avm2_ops.c").read_text(encoding="utf8")


def body(text, signature):
    start = text.index("\n{", text.index(signature))
    return text[start:text.index("\n}", start)+2]


code = r"""
#include <stdint.h>
enum { OTHER, AVM2_VALUE_INTEGER=3, AVM2_VALUE_NUMBER=4 };
struct Avm2Value { int kind; struct { int32_t i; double d; } u; };
constexpr Avm2Value avm2_integer(int32_t i) { return {3,{i,0}}; }
constexpr Avm2Value avm2_number(double d) { return {4,{0,d}}; }
constexpr double number(Avm2Value v) { return v.kind == 3 ? v.u.i : v.u.d; }
constexpr bool same(Avm2Value a, Avm2Value b) {
    return a.kind == b.kind && __builtin_bit_cast(uint64_t,number(a)) ==
                               __builtin_bit_cast(uint64_t,number(b));
}
#define AVM2_ARITH_CHECK_VAL(...)
#define avm2_coerce_to_number(ctx,v) number(v)
constexpr int avm2_both_numeric(Avm2Value a, Avm2Value b)
""" + body(ops, "static inline int avm2_both_numeric(")
add = body(values, "Avm2Value avm2_op_add_values(")
code += "\nconstexpr Avm2Value original_add(Avm2Value a, Avm2Value b)" + \
        add[:add.index("if (avm2_value_is_xmlish")] + "return {}; }\n"
code += "#define avm2_op_add(act,a,b) original_add(a,b)\n"
code += "constexpr Avm2Value fast(Avm2Value a, Avm2Value b)" + \
        body(ops, "static inline Avm2Value avm2_op_add_fast(") + "\n"
for op in ("multiply", "divide", "subtract"):
    code += f"constexpr Avm2Value original_{op}(Avm2Value a, Avm2Value b)" + \
            body(generic, f"Avm2Value avm2_op_{op}(") + "\n"

push = ["\tstk[sp++] = avm2_integer(1);", "\tstk[sp++] = avm2_number(act->file->data->doubles[1]);"]
inputs = [["avm2_integer("+s+")" for s in ("INT32_MIN","-1","0","1","INT32_MAX")],
          ["avm2_number("+s+")" for s in ("-0.0","0.0","0.01","-0.9","1.5","1e40","-1e-40")]]
count = 0
for statement, name in BINARY.items():
    operation = name.removesuffix("_fast")
    for i, left in enumerate(inputs):
        for j, right in enumerate(inputs):
            result = list(specialize([push[i],push[j],statement], Counter()))[-1]
            result = result.replace("avm2_op_add_fast(act, ", "fast(")
            function = f"case_{name}_{i}_{j}"
            code += f"constexpr bool {function}(Avm2Value a, Avm2Value b) {{\n"
            code += "Avm2Value stk[2]={a,b}; unsigned sp=2;\n" + result
            code += f"return sp==1 && same(stk[0],original_{operation}(a,b)); }}\n"
            for a in left:
                for b in right:
                    if operation == "divide" and b in ("avm2_integer(0)","avm2_number(0.0)","avm2_number(-0.0)"):
                        continue
                    code += f"static_assert({function}({a},{b}));\n"
                    count += 1
code += "static_assert(fast({},avm2_integer(0)).kind == OTHER);\n"
clang = ROOT / "wintools/llvm-mingw/llvm-mingw-20261215-ucrt-x86_64/bin/x86_64-w64-mingw32-clang.exe"
subprocess.run([str(clang), "-std=c++20", "-x", "c++", "-fsyntax-only", "-ffp-contract=off",
                "-ferror-limit=2", "-"], input=code, text=True, check=True)
print(f"PASS {count} finite arithmetic comparisons and fallback dispatch")
