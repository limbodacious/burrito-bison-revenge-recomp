"""Fetch verified Windows build dependencies into this checkout. Python 3.11+."""
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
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
ARCHIVES = (
    ("llvm-mingw", "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/llvm-mingw-20261215-ucrt-x86_64.zip",
     "3a8a99a53ba23f48e8f9c41214e3170a97aeb1b0b7d9dd2eb4e2c514669a2797"),
    ("wgpu", "https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-windows-x86_64-gnu-release.zip",
     "d471e3614733c1d4ddd61bfd19868356477d0d37bf531bf8c6cb64a7f579bd2a"),
    ("sdl3", "https://github.com/libsdl-org/SDL/releases/download/release-3.4.22/SDL3-devel-3.4.22-mingw.zip",
     "18ae5d4d6fd5ee3d2f1b1333d317f849a3e0ac4dc1c607e2d8adc20a652ad24f"),
    ("zlib", "https://github.com/madler/zlib/archive/refs/tags/v1.3.1.tar.gz",
     "17e88863f3600672ab49182f217281b6fc4d3c762bde361935e436a95214d05c"),
)

# Parts of the compiler for other processors and tools the build never runs (about 300 MB).
UNUSED = re.compile(r"llvm-mingw-[^/]+/((aarch64|armv7|i686|arm64ec)-w64-mingw32/|python/|bin/((aarch64|armv7|i686|arm64ec)-"
                    r"|liblldb|libpython|clangd|clang-tidy))")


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


def install_file(data, dest, checking):
    if checking:
        local(dest)
        if not dest.is_file() or digest(dest) != hashlib.file_digest(data, "sha256").hexdigest():
            raise ValueError(f"Missing or changed tool file {dest}. Use a clean checkout.")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as target:
        shutil.copyfileobj(data, target)


def unpack(src, out, checking=False):
    # Only create ordinary files, under a new private directory. Never restore
    # archive metadata, links, devices, or permissions. Publish only on success.
    if src.suffix == ".zip":
        with zipfile.ZipFile(src) as z:
            for item in z.infolist():
                if UNUSED.match(item.orig_filename):
                    continue
                dest = out / member(item.orig_filename)
                if stat.S_ISLNK(item.external_attr >> 16):
                    raise ValueError("Link in ZIP")
                if item.is_dir():
                    continue
                with z.open(item) as data:
                    install_file(data, dest, checking)
    else:
        with tarfile.open(src, "r:gz") as tar:
            for item in tar:
                rel = member(item.name)
                if item.isdir():
                    continue
                if not item.isfile():
                    raise ValueError("Non-file in tar")
                if len(rel.parts) != 2 or rel.parts[0] != "zlib-1.3.1" or rel.suffix not in (".c", ".h"):
                    continue
                dest = out / rel
                with tar.extractfile(item) as data:
                    install_file(data, dest, checking)


def get_tools():
    for folder, url, want in ARCHIVES:
        print(f"Checking {folder}", flush=True)
        src = fetch(url, R / "dl" / url.rsplit("/", 1)[1], want, 256 << 20)
        dest = local(R / folder)
        if dest.exists():
            unpack(src, dest, checking=True)
            src.unlink()   # the download is not needed once unpacked
            continue
        with tempfile.TemporaryDirectory(dir=R) as stage:
            out = Path(stage) / "files"
            out.mkdir()
            unpack(src, out)
            out.rename(dest)
        src.unlink()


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
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(get, manifest))


if __name__ == "__main__":
    get_tools()
