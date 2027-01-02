"""The art, intro and sounds as files beside the program, in game-data, so the program itself holds none of them.
Used by build_win.py; winport/win_game_data.c reads the files at start. Its check: python -I tools/check_game_data.py
game-data holds the player's own bbr_k.swf (intro and sounds are read out of it) and the three big drawing tables, packed."""
import os, pathlib, re, shutil, struct, sys, zlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from from_swf import image, verify

FOLDER, SWF = "game-data", "bbr_k.swf"
COLUMNS = {"path_data": 12}   # stored column by column, which packs a third smaller
INCBIN = r'(?m)^(\w+):\n\t\.incbin "([^"]+)"'


def write_new(path, text):
    if not path.exists() or path.read_text() != text: path.write_text(text, newline="\n")


def tables(asm, folder):
    """name: file, for each table an assembler file includes."""
    return {name: folder / file for name, file in re.findall(INCBIN, asm)}


def room(files):
    """Assembler text that only reserves the tables' memory."""
    return "".join(f"\t.bss\n\t.globl {name}\n\t.p2align 4\n{name}:\n\t.space {f.stat().st_size}\n" for name, f in files.items())


def packed_name(name): return f"{name}.{COLUMNS.get(name, 1)}.z6"   # says how it was packed, so another way means another file


def press(name, src, packed):
    k, z = COLUMNS.get(name, 1), packed / packed_name(name)
    if not z.exists() or z.stat().st_mtime < src.stat().st_mtime:
        data = src.read_bytes()
        z.write_bytes(zlib.compress(b"".join(data[i::k] for i in range(k)), 6))   # 9 takes three times as long and saves nothing


def header(files, packed, wrapper, game, sounds):
    """C text: what win_game_data.c and convert/first_start.cpp must find in each file. wrapper, game and sounds are the three SWFs' bytes."""
    intro_image, game_image = image(verify(wrapper, "intro")), image(verify(game, "game"))
    numbers = {"SWF_SIZE": len(wrapper), "SWF_CRC": zlib.crc32(wrapper), "INTRO_IMAGE_SIZE": len(intro_image),
               "GAME_AT": intro_image.index(game), "GAME_SIZE": len(game),
               "SOUNDS_AT": game_image.index(verify(sounds, "sounds")), "SOUNDS_SIZE": len(sounds), "SOUNDS_IMAGE_SIZE": len(image(sounds))}
    rows = []
    for name, f in files.items():
        file = packed_name(name)
        with (packed / file).open("rb") as z:
            z.seek(-4, os.SEEK_END)
            adler, = struct.unpack(">I", z.read())
        rows.append(f'\tX({name}, L"{file}", {f.stat().st_size}u, {COLUMNS.get(name, 1)}u, {adler}u)')
    return ("// Written by tools/game_data.py\n" + "".join(f"#define GAME_DATA_{k} {v}u\n" for k, v in numbers.items())
            + "// name, file, size, columns, checksum\n#define GAME_TABLES(X) \\\n" + " \\\n".join(rows) + "\n")


def deliver(files, packed, wrapper_file, app):
    """Put the files beside the program."""
    to = app / FOLDER
    to.mkdir(exist_ok=True)
    for src, name in [(packed / packed_name(n), packed_name(n)) for n in files] + [(wrapper_file, SWF)]:
        shutil.copyfile(src, to / (name + ".tmp"))
        os.replace(to / (name + ".tmp"), to / name)


def share(app, other):
    """A test copy of the program in another folder reads the same files, without using disk space."""
    if not (app / FOLDER).is_dir(): return   # a program from before this change carries its own
    to = pathlib.Path(other) / FOLDER
    to.mkdir(exist_ok=True)
    for f in (app / FOLDER).iterdir():
        if not (to / f.name).exists(): os.link(f, to / f.name)
        elif not (to / f.name).samefile(f) and (to / f.name).read_bytes() != f.read_bytes():
            sys.exit(f"ERROR {to / f.name} is from another build; nothing was started")
