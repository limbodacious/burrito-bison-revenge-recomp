"""Package the local SDL3 flight project; run: python -I tools/build_flight.py.
Each run creates a new directory under build/flight, including on failure.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import guard
from get_wintools import LLVM, compiler_env


def main():
    guard.heavy("the flight build", 0.1)
    compiler = LLVM / "bin/x86_64-w64-mingw32-clang.exe"
    sdl = ROOT / "wintools/sdl3/SDL3-3.4.22/x86_64-w64-mingw32"
    sources = [ROOT / name for name in (
        "platform/main.c", "render/renderer.c", "game/flight.c", "view/view.c")]
    required = [compiler, sdl / "bin/SDL3.dll", sdl / "lib/libSDL3.dll.a",
                sdl / "include/SDL3/SDL.h", ROOT / "tools/flight_art.py", *sources]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("missing " + ", ".join(missing))

    parent = ROOT / "build/flight"
    parent.mkdir(parents=True, exist_ok=True)
    output = pathlib.Path(tempfile.mkdtemp(prefix="flight-", dir=parent)).resolve()
    executable = output / "Flight.exe"
    command = [str(compiler), "-std=c11", "-O2", "-ffp-contract=off", "-mwindows",
               f"-I{sdl / 'include'}", f"-I{ROOT}", *(str(path) for path in sources),
               f"-L{sdl / 'lib'}", "-lSDL3", "-lm", "-o", str(executable)]
    environment = compiler_env()
    environment.update(TMP=str(output), TEMP=str(output), TMPDIR=str(output))
    result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True,
                            text=True, errors="replace")
    if result.returncode:
        raise RuntimeError("compile failed: " + " ".join((result.stderr or result.stdout).split()))
    shutil.copyfile(sdl / "bin/SDL3.dll", output / "SDL3.dll")
    result = subprocess.run([sys.executable, "-I", str(ROOT / "tools/flight_art.py"), str(output)],
                            cwd=ROOT, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError("art generation failed: " + " ".join((result.stderr or result.stdout).split()))
    for name in ("Flight.exe", "SDL3.dll", "atlas.bmp", "atlas.txt"):
        path = output / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"missing or empty output: {path}")
    print(f"PASS {executable}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        print(f"ERROR build flight: {error}; run: python -I tools/build_flight.py", file=sys.stderr)
        sys.exit(1)
