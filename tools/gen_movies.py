"""Write the runtime registry for movies prepared by from_swf.py."""
import sys, re, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from from_swf import MOVIES, image, read_swf, verify

LIST = [("sounds", "snd_"), ("intro", "jb_")]
ART = {"jb_"}   # movies with pictures; sounds.swf has none
KEEP = {"jb_": ("jb_intro_19", "drips_32", "hairs_beast_30", "beast_21")}   # the only classes whose code runs

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
def write(path, data):
    if not path.exists() or path.read_bytes() != data: path.write_bytes(data)
asm, ext, rows, fill = [], [], [], []

def art(prefix, code):   # its picture tables have the same names as the game's: rename them and hand them to the registry
    src = (code/"RecompiledTags/draws.c"); text = src.read_text(encoding="latin-1")
    names = re.findall(r"(?m)^(?:u8|u16|u32|s32|float|unsigned char) (\w+)(?:\[[^\n]*?\])* =", text)
    n = lambda a, size: f"sizeof({prefix}{a}) / {size}"
    table = [("shape_data", "shape_vert_count", 16), ("color_data", "color_count", 16), ("uninv_mat_data", "uninv_mat_count", 64),
             ("gradient_data", "gradient_count", 1024), ("path_data", "path_count", 12), ("transform_data", "transform_count", 64),
             ("cxform_data", "cxform_count", 80), ("bitmap_descs", "bitmap_count", 16), ("text_data", "text_count", 4),
             ("glyph_data", "glyph_count", 16), ("morph_end_shape_data", "morph_end_vert_count", 8),
             ("morph_end_color_data", "morph_end_color_count", 16)]
    s = [f"\te->{a}_ptr = (const void*) {prefix}{a}; e->{c} = {n(a, z)};" for a, c, z in table]
    s += [f"\te->{a}_ptr = (const void*) {prefix}{a};" for a in ("bitmap_data", "text_char_codes", "stroke_centre_data", "stroke_run_flags",
          "stroke_snap_data", "stroke_path_data", "glyph_path_index", "glyph_path_data", "morph_paint_data")]
    s += [f"\te->{a}_data_ptr = (const void*) {prefix}{a}_data; e->{a}_count = {prefix}{a}_count;" for a in ("stroke_run", "fill_run", "glyph_low", "morph_run")]
    s += [f"\te->stroke_centre_count = sizeof({prefix}stroke_centre_data) / 8;", "\tif (e->stroke_run_count == 0) e->stroke_run_data_ptr = NULL;"]
    write(out/f"{prefix}draws.c", ("// Written by tools/gen_movies.py\n#include <recomp.h>\n#include <libswf/swf.h>\n"
        + "".join(f"#define {a} {prefix}{a}\n" for a in names) + f'#include "{(out.parent/"lifted"/(prefix + "tables.c")).as_posix()}"\n' + "".join(f"#undef {a}\n" for a in names)
        + f"void {prefix}art(MovieEntry* e)\n{{\n" + "\n".join(s) + "\n}\n").encode())
    ext.append(f"void {prefix}art(MovieEntry* e);")

def registry(prefix, code):   # the class list, with the classes we do not want left as plain clips
    s = (code/f"RecompiledABC/{prefix}abc_registry.c").read_text(encoding="utf-8"); keep = KEEP.get(prefix)
    if keep: s = re.sub(r'(\{ \d+, )"(?:[\w.]*\.)?(\w+)"', lambda m: m[0] if m[2] in keep else m[1] + "NULL", s)
    write(out/f"{prefix}abc_registry.c", s.encode())
for i, (name, prefix) in enumerate(LIST, 1):
    raw = verify(read_swf(MOVIES/f"{name}.swf"), name)
    code = MOVIES/name
    c = (code/"RecompiledTags/constants.h").read_text(encoding="utf-8")
    get = lambda k: int(re.search(rf"#define {k} (\d+)", c)[1])
    img = image(raw)
    for kind, data in (("raw", raw), ("image", img)):
        f = out/f"{name}.{kind}"; write(f, data); sym = f"bbr_{prefix}{kind}"
        asm.append(f'\t.data\n\t.globl {sym}\n\t.p2align 4\n{sym}:\n\t.incbin "{f.as_posix()}"\n')
        ext.append(f"extern const u8 {sym}[];")
    ext.append(f"extern const Avm2MovieTables {prefix}avm2_movie_tables;")
    registry(prefix, code)
    if prefix in ART: art(prefix, code); fill.append(f"\t{prefix}art(&movies[{i-1}]);")
    rows.append(f'\t{{ .filename = "{name}.swf", .swf_version = {get("SWF_VERSION")}, .frame_count = {get("SWF_FRAME_COUNT")},\n'
                f'\t  .stage_width = {get("FRAME_WIDTH")}, .stage_height = {get("FRAME_HEIGHT")}, .movie_id = {i}, .file_size = {len(raw)},\n'
                f'\t  .avm2_tables = &{prefix}avm2_movie_tables, .swf_bytes = bbr_{prefix}image, .swf_bytes_len = {len(img)},\n'
                f'\t  .raw_bytes = bbr_{prefix}raw, .raw_bytes_len = {len(raw)} }},')
write(out/"movie_data.S", "".join(asm).encode())
write(out/"movie_registry.c", ("// Written by tools/gen_movies.py\n#include <string.h>\n#include <libswf/swf.h>\n#include <avm2/avm2_abc.h>\n"
    + "\n".join(ext) + "\nstatic MovieEntry movies[] = {\n" + "\n".join(rows) + "\n};\n"
    + "__attribute__((constructor)) static void add_art(void)\n{\n" + "\n".join(fill) + "\n}\n"
    + "#define COUNT ((int) (sizeof(movies) / sizeof(movies[0])))\n"
    + "MovieEntry* getMovieEntryAt(int i) { return i >= 0 && i < COUNT ? &movies[i] : NULL; }\n"
    + "MovieEntry* getPreludeEntry(int i) { (void) i; return NULL; }\n"
    + "MovieEntry* findMovieEntry(const char* name)\n{\n\tfor (int i = 0; i < COUNT; i++) if (!strcmp(movies[i].filename, name)) return &movies[i];\n\treturn NULL;\n}\n").encode())
print("movies:", ", ".join(m[0] for m in LIST))
