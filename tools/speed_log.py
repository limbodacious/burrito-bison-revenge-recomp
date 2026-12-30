"""Speed of finished test runs, one line each. usage: python -I tools/speed_log.py <run folder or log.txt> ...
steady = share of seconds at 44 fps or more; low = the slowest twentieth. The first 5 s of play are left out."""
import pathlib, re, sys
for a in sys.argv[1:]:
    p = pathlib.Path(a); p = p/"log.txt" if p.is_dir() else p
    t = p.read_text(encoding="utf-8", errors="replace")
    r = [tuple(map(float, m)) for m in re.findall(r"\[fps\] ([\d.]+)  script ([\d.]+) ms  draw ([\d.]+) ms  worst (\d+) ms.*?cpu ([\d.]+)", t)][5:]
    if len(r) < 10: print("ERROR", p.parent.name, "too short:", len(r), "seconds"); continue
    f = sorted(x[0] for x in r); mid = lambda i: sorted(x[i] for x in r)[len(r)//2]
    late = [int(x) for x in re.findall(r"  late (\d+)", t)][5:]
    print(f"{p.parent.name}: median {f[len(f)//2]:.0f} fps, low {f[len(f)//20]:.0f}, steady {100*sum(x >= 44 for x in f)//len(f)}%, "
          f"script {mid(1):.0f} ms, draw {mid(2):.0f} ms, cpu {mid(4):.0f} ms, longest {max(x[3] for x in r):.0f} ms" + (f", late {sum(late)}" if late else ""))
