"""Write settings.ini beside the program with the defaults in winport/win_settings.c, so it is there before the first start.
usage: python -I tools/make_settings.py [folder]      A file that is there keeps every value; only missing rows are added."""
import ast, pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
def rows():
    t = (ROOT/"winport/win_settings.c").read_text(encoding="utf-8")
    t = t[t.index("static const char defaults[] ="):t.index("static char* word(")]
    return "".join(ast.literal_eval(m) for m in re.findall(r'^\t("(?:[^"\\]|\\.)*")', t, re.M))
def key(line):
    m = re.match(r"\s*(\w+)\s*=", line.split(";")[0]); return m and m[1].lower()
def make(folder):
    f, text = pathlib.Path(folder)/"settings.ini", rows()
    assert sum(map(bool, map(key, text.splitlines()))) >= 20 and text.endswith("\r\n"), "defaults not read whole"
    if not f.exists(): f.write_bytes(text.encode()); return "written"
    old = f.read_bytes().decode("utf-8", "surrogateescape"); have = {key(l) for l in old.splitlines()}
    new = [l for l in text.splitlines() if key(l) and key(l) not in have]
    if new: f.write_bytes((old.rstrip("\r\n") + "\r\n" + "\r\n".join(new) + "\r\n").encode("utf-8", "surrogateescape"))
    return f"kept, {len(new)} rows added"
if __name__ == "__main__": print("settings.ini:", make(sys.argv[1] if len(sys.argv) > 1 else ROOT/"build/win/app"))
