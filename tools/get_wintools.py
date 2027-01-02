"""Fetch verified Windows build dependencies into this checkout. Python 3.11+."""
import hashlib
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import struct
import subprocess
import tarfile
import tempfile
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "wintools"
REV = "02621d76b28adefa2c7fb88a974fcf9f5797b559"
RAW = f"https://raw.githubusercontent.com/PeerInfinity/SWFRecomp-CC/{REV}/"
DEMO = "https://peerinfinity.github.io/SWFRecomp-CC/recompiler/"
COMPILER = {
    "SWFRecomp.js": "9e654da339db20f249a1a0a0fdb496c56656f1f8c616853804edacab99786ac7",
    "SWFRecomp.wasm": "6b569c1e6b4d3b2d616b2d886eb52444ea89d9a1edff9c8261557e2bfe5e408a",
}
NODE = R / "node-v24.19.0/node.exe"
NODE_HASH = "3602f2bb1a10f2cbab4c36886218a33c1ab3db87290e73b033c46c77147d0237"
LLVM = R / "llvm-mingw/llvm-mingw-20261215-ucrt-x86_64"
ZLIB = R / "zlib/zlib-1.3.1"
# Zip files on GitHub. Only the files wintools.sha256 names are fetched out of them, each checked by its own hash:
# the compiler alone is 256 MB as a whole, and the build needs a fifth of it (tools/list_wintools.py makes the list).
ZIPS = {
    "llvm-mingw": "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/llvm-mingw-20261215-ucrt-x86_64.zip",
    "wgpu": "https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-windows-x86_64-gnu-release.zip",
    "sdl3": "https://github.com/libsdl-org/SDL/releases/download/release-3.4.22/SDL3-devel-3.4.22-mingw.zip",
}
ZLIB_TAR = ("https://github.com/madler/zlib/archive/refs/tags/v1.3.1.tar.gz",
            "17e88863f3600672ab49182f217281b6fc4d3c762bde361935e436a95214d05c")


def compiler_env():
    env = {k: v for k, v in os.environ.items() if k.upper() not in {
        "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "COMPILER_PATH", "LIBRARY_PATH",
        "CCC_OVERRIDE_OPTIONS", "CLANG_CONFIG_FILE_SYSTEM_DIR", "CLANG_CONFIG_FILE_USER_DIR"}}
    env["PATH"] = str(LLVM/"bin") + os.pathsep + str(Path(os.environ["SystemRoot"])/"System32")
    return env


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def local(path):
    # Reject existing junctions and symlinks, including parents of a new file.
    here = ROOT
    for part in path.relative_to(ROOT).parts:
        if part == "..":
            raise ValueError(f"Invalid local path {path}")
        here /= part
        try:
            info = here.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Refusing link or junction at {here}")
    return path


def fetch(url, dest, want, limit=32 << 20):
    local(dest)
    if dest.exists():
        if digest(dest) != want:
            raise ValueError(f"Wrong SHA-256 for cached {dest.name}. Expected {want}. Use a clean checkout.")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        tmp = Path(stage) / "download"
        with urllib.request.urlopen(url, timeout=60) as src, tmp.open("xb") as out:
            if not src.geturl().startswith("https://"):
                raise ValueError("Insecure redirect")
            while block := src.read(1 << 20):
                if out.tell() + len(block) > limit:
                    raise ValueError(f"Oversize download for {dest.name}")
                out.write(block)
        if digest(tmp) != want:
            raise ValueError(f"Wrong SHA-256 for {dest.name} from {url}. Expected {want}.")
        tmp.rename(dest)
    return dest


def member(name):
    reserved = os.path.isreserved if hasattr(os.path, "isreserved") else lambda p: PureWindowsPath(p).is_reserved()
    parts = name.removesuffix("/").split("/")
    for part in parts:
        if (part in ("", ".", "..") or part.endswith((" ", ".")) or reserved(part)
                or any(c in '\\:<>|"*?' or ord(c) < 32 for c in part)):
            raise ValueError(f"Invalid archive path {name!r}")
    return Path(*parts)


class Remote:
    """A file on the web, read in pieces."""
    def __init__(self, url):
        self.url = url
        with self.ask("bytes=0-0") as r:
            if r.status != 206:
                raise ValueError(f"No partial downloads from {url}")
            self.size = int(r.headers["Content-Range"].rsplit("/", 1)[1])
            self.url = r.geturl()   # where the first address leads, so later pieces skip that step

    def ask(self, part):
        r = urllib.request.urlopen(urllib.request.Request(self.url, headers={"Range": part}), timeout=60)
        if not r.geturl().startswith("https://"):
            raise ValueError("Insecure redirect")
        return r

    def read(self, start, end):
        for attempt in range(3):
            try:
                with self.ask(f"bytes={start}-{end - 1}") as r:
                    data = r.read(end - start + 1) if r.status == 206 else b""
                if len(data) == end - start:
                    return data
            except OSError:
                if attempt == 2:
                    raise
        raise ValueError(f"Incomplete download from {self.url}")


def contents(far):
    """name: (where, packed size, size, method) for all files in a zip. Every value is checked again by the file's hash."""
    tail = far.read(max(0, far.size - 65557), far.size)
    at = tail.rindex(b"PK\5\6")
    count, size, start = struct.unpack_from("<HII", tail, at + 10)
    if 0xFFFFFFFF in (size, start) or count == 0xFFFF:
        raise ValueError("Unexpected zip format")
    d, p, out = far.read(start, start + size), 0, {}
    while p < len(d):
        if d[p:p + 4] != b"PK\1\2":
            raise ValueError("Damaged zip list")
        method, = struct.unpack_from("<H", d, p + 10)
        packed, full, n, extra, note = struct.unpack_from("<IIHHH", d, p + 20)
        where, = struct.unpack_from("<I", d, p + 42)
        out[d[p + 46:p + 46 + n].decode("utf-8")] = (where, packed, full, method)
        p += 46 + n + extra + note
    return out


def wanted(folder):
    """The files of one zip the build needs: name: hash."""
    lines = Path(__file__).with_name("wintools.sha256").read_text(encoding="utf-8").splitlines()
    rows = (line.split(" ", 2) for line in lines if line)
    return {name: want for want, where, name in rows if where == folder}


def get_zip(folder, pool):
    dest, need = local(R / folder), wanted(folder)
    if dest.exists():
        for name, want in need.items():
            f = local(dest / member(name))
            if not f.is_file() or digest(f) != want:
                raise ValueError(f"Missing or changed tool file {f}. Use a clean checkout.")
        return
    far = Remote(ZIPS[folder])
    have = contents(far)
    if missing := need.keys() - have.keys():
        raise ValueError(f"Not in {folder}: {min(missing)}")
    # Files that lie close together come in one piece, up to 4 MB.
    pieces, last = [], None
    for name in sorted(need, key=lambda n: have[n][0]):
        where, packed = have[name][:2]
        end = min(where + 30 + len(name.encode()) + 256 + packed, far.size)   # 256: more than a zip's own notes on a file take
        if last and where - last[1] < 100_000 and end - last[0] < 4 << 20:
            last[1] = max(last[1], end)
            last[2].append(name)
        else:
            last = [where, end, [name]]
            pieces.append(last)

    with tempfile.TemporaryDirectory(dir=R) as stage:
        out = Path(stage) / "files"

        def get(piece):
            start, end, names = piece
            data = far.read(start, end)
            for name in names:
                where, packed, full, method = have[name]
                p = where - start
                n, extra = struct.unpack_from("<HH", data, p + 26)
                p += 30 + n + extra
                body = data[p:p + packed]
                if method == 8:
                    body = zlib.decompressobj(-15).decompress(body, full + 1)
                if hashlib.sha256(body).hexdigest() != need[name]:
                    raise ValueError(f"Wrong SHA-256 for {name} from {ZIPS[folder]}")
                f = out / member(name)
                f.parent.mkdir(parents=True, exist_ok=True)
                with f.open("xb") as target:
                    target.write(body)
        list(pool.map(get, pieces))
        out.rename(dest)


def get_zlib():
    url, want = ZLIB_TAR
    if local(ZLIB).is_dir():
        return
    src = fetch(url, R / "dl" / url.rsplit("/", 1)[1], want)
    with tempfile.TemporaryDirectory(dir=R) as stage:
        out = Path(stage) / "files"
        with tarfile.open(src, "r:gz") as tar:
            for item in tar:
                rel = member(item.name)
                if item.isfile() and len(rel.parts) == 2 and rel.parts[0] == ZLIB.name and rel.suffix in (".c", ".h"):
                    (out / rel.parts[0]).mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(item) as data, (out / rel).open("xb") as target:
                        shutil.copyfileobj(data, target)
        out.rename(local(R / "zlib"))
    src.unlink()


def get_tools():
    local(R).mkdir(exist_ok=True)
    print("Getting the compiler and libraries", flush=True)
    with ThreadPoolExecutor(4) as each, ThreadPoolExecutor(12) as pool:
        for job in [each.submit(get_zlib)] + [each.submit(get_zip, folder, pool) for folder in ZIPS]:
            job.result()


def get_converter():
    global NODE
    # Pages serves only one build. The hashes identify the deployment at REV.
    for name, want in COMPILER.items():
        try:
            fetch(DEMO + name, ROOT / "recompiler" / name, want)
        except (OSError, ValueError) as e:
            raise ValueError(f"{e} Need both original SWFRecomp.js and SWFRecomp.wasm "
                             f"from deployment {REV} in recompiler/. Newer builds are incompatible.") from e
    have = shutil.which("node")
    if have:
        v = subprocess.run([have, "--version"], capture_output=True, text=True).stdout.strip()
        if v.startswith("v") and int(v[1:].split(".")[0]) >= 20:
            print(f"Using your Node {v}", flush=True)
            NODE = Path(have)
            return
    fetch("https://nodejs.org/dist/v24.19.0/win-x64/node.exe", NODE, NODE_HASH, 128 << 20)


def get_converter_source(to):
    """The converter's own C++ at REV, for FirstStart.exe. converter.sha256 lists the files it needs."""
    def get(line):
        want, name = line.split()
        fetch(RAW + "SWFRecomp/" + name, to / member(name), want)
    manifest = Path(__file__).with_name("converter.sha256").read_text().splitlines()
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(get, manifest))


def get_runtime(bundle):
    def get(line):
        want, name = line.split()
        rel = member(name)
        if name == "build.sh":
            path = "SWFRecomp/wasm_wrappers/bundle/build.sh"
        elif name in ("runtime/main.c", "runtime/display_bridge.c"):
            path = "SWFRecomp/wasm_wrappers/" + rel.name
        else:
            path = "SWFModernRuntime/" + rel.relative_to("runtime").as_posix()
        fetch(RAW + path, bundle / rel, want)
    manifest = Path(__file__).with_name("runtime.sha256").read_text().splitlines()
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(get, manifest))


if __name__ == "__main__":
    get_tools()
