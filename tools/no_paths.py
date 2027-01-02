"""Blank this PC's folder (and with it the Windows user name) in a finished program: compilers write it into error messages.
Same length, so nothing in the program moves. usage: python -I tools/no_paths.py <program> ..."""
import pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
def blank(path):
    path = pathlib.Path(path); old = new = path.read_bytes()
    for root in (ROOT, pathlib.Path.home()):
        for text in (str(root), root.as_posix(), str(root).replace("\\", "\\\\")):
            for kind in ("utf-8", "utf-16le"):
                find = text.encode(kind); new = re.sub(re.escape(find), lambda m: ("-" * len(text)).encode("ascii" if kind == "utf-8" else kind).ljust(len(find), b"-"), new, flags=re.I)
    assert len(new) == len(old)
    if new != old: path.write_bytes(new)
    return sum(a != b for a, b in zip(old, new)) if new != old else 0
if __name__ == "__main__":
    for p in sys.argv[1:]: print(p, blank(p), "bytes blanked")
