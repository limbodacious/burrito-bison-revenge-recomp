"""Changes to the SWFRecomp converter for the Windows program a player runs (the Node one stays as it is).
It works in memory (winport/convert/first_start.cpp): the SWF comes from there, its three giant tables are kept as numbers,
a shape's edges are not copied, and only the art is made. The code it would write is already in the program.
usage: python -I tools/patch_converter.py <converter source folder> <output folder>"""
import pathlib, re, sys

SRC, OUT = map(pathlib.Path, sys.argv[1:3])


def patch(rel, pairs):
    t = (SRC / rel).read_text(encoding="utf-8")
    for old, new, n in pairs:
        if t.count(old) != n: sys.exit(f"ERROR patch_converter: {rel} has {t.count(old)} of {n}: {old[:70]!r}")
        t = t.replace(old, new)
    to = OUT / rel
    to.parent.mkdir(parents=True, exist_ok=True)
    if not to.exists() or to.read_text(encoding="utf-8") != t: to.write_text(t, encoding="utf-8", newline="\n")


WALK = "std::vector<Path>& path_stack"
CLOSED = "std::vector<std::vector<Path>>& closed_paths"
patch("include/swf.hpp", [
    ("std::stringstream shape_data;", "Table shape_data{false};", 1),
    ("std::stringstream transform_data;", "Table transform_data{true};", 1),
    ("std::stringstream path_data;", "Table path_data{true};", 1),
    ("void recompileMatrix(MATRIX matrix, std::stringstream& out);", "template <class Out> void recompileMatrix(MATRIX matrix, Out& out);", 1),
    ("void recompileGradientMatrix(MATRIX matrix, std::stringstream& out);", "template <class Out> void recompileGradientMatrix(MATRIX matrix, Out& out);", 1),
    ("std::string shapeRows();", "void shapeRows();", 1),
    # one step of a walk along the edges: the edge itself stays where it is
    ("\tstruct Shape\n\t{", "\tstruct Step\n\t{\n\t\tPath* path;\n\t\tbool backward;\n\t};\n\n\tstruct Shape\n\t{", 1),
    (WALK, WALK.replace("Path>", "Step>"), 1), (CLOSED, CLOSED.replace("Path>", "Step>"), 1),
    ("#pragma once", '#pragma once\n#include "table.h"', 1),
    ("void finalizeAbcEmit();", "void finalizeAbcEmit(Context& context);", 1),
])
source = (SRC / "src/swf.cpp").read_text(encoding="utf-8")
start = source.index("			case 'Z':")
lzma = source[start:source.index("			default:", start)]
cycle = "\t\t\t\tfor (auto& cycle : closed_paths)"
patch("src/swf.cpp", [
    (WALK, WALK.replace("Path>", "Step>"), 4), (CLOSED, CLOSED.replace("Path>", "Step>"), 4),
    ("std::vector<Path> path_stack;", "std::vector<Step> path_stack;", 1),
    ("std::vector<std::vector<Path>> closed_paths;", "std::vector<std::vector<Step>> closed_paths;", 1),
    ("std::vector<Path>& cycle = closed_paths[i];", "std::vector<Step>& cycle = closed_paths[i];", 1),
    ("cycle[j].verts", "cycle[j].path->verts", 5), ("cycle[0].fill_style", "cycle[0].path->fill_style", 2),
    ("Path& p = cycle[j];", "const Path& p = *cycle[j].path;", 1), ("^ p.backward", "^ cycle[j].backward", 1),
    ("node == path_stack[0].front || node == path_stack[0].back", "node == path_stack[0].path->front || node == path_stack[0].path->back", 1),
    ("""			std::vector<Path> cycle;

			for (size_t i = 0; i < path_stack.size(); ++i)
			{
				cycle.push_back(path_stack[i]);
			}

			closed_paths.push_back(cycle);""", "\t\t\tclosed_paths.push_back(path_stack);", 1),
    ("""		path_stack.push_back(*node->path);

		path_stack.back().backward = node == node->path->front;""", "\t\tpath_stack.push_back({ node->path, node == node->path->front });", 1),
    ("void SWF::recompileMatrix(MATRIX matrix, std::stringstream& out)", "template <class Out> void SWF::recompileMatrix(MATRIX matrix, Out& out)", 1),
    ("void SWF::recompileGradientMatrix(MATRIX matrix, std::stringstream& out)", "template <class Out> void SWF::recompileGradientMatrix(MATRIX matrix, Out& out)", 1),
    # a bitmap fill's last word is finished later: remember which word it is
    ("""		char word[16];
		snprintf(word, sizeof(word), "0x%08X", index);
		bitmap_style_at.push_back((size_t) shape_data.tellp());
		shape_data << word;""", "\t\tbitmap_style_at.push_back(shape_data.size());\n\t\tshape_data << index;", 1),
    ("""	std::string SWF::shapeRows()
	{
		std::string rows = shape_data.str();""", "\tvoid SWF::shapeRows()\n\t{", 1),
    ("""			u32 index = (u32) strtoul(rows.substr(at, 10).c_str(), nullptr, 16);
			index = """, "\t\t\tu32& index = shape_data[at];\n\t\t\tindex = ", 1),
    ("""			char word[16];
			snprintf(word, sizeof(word), "0x%08X", index);
			rows.replace(at, 10, word);
		}
		return rows;""", "\t\t}", 1),
    ("""		context.out_draws << "u32 shape_data[" << to_string(current_tri ? 3*current_tri : 1) << "][4] =" << endl
						  << "{" << endl
						  << (current_tri ? shapeRows() : "\\t0\\n")
						  << "};" << endl
						  << endl
						  << "float transform_data[" << to_string(current_transform ? current_transform : 1) << "][16] =" << endl
						  << "{" << endl
						  << (current_transform ? transform_data.str() : "\\t0\\n")
						  << "};" << endl
						  << endl
""", """		shapeRows();
		context.shape_data = shape_data.take();
		context.transform_data = transform_data.take();
		context.path_data = path_data.take();
		context.out_draws
""", 1),
    ("""						  << "float path_data[" << to_string(current_path_entry ? current_path_entry : 1) << "][3] =" << endl
						  << "{" << endl
						  << (current_path_entry ? path_data.str() : "\\t{0}\\n")
						  << "};" << endl;
""", "\t\t\t\t\t\t  << endl;\n", 1),
    ("""		ifstream swf_file(context.swf_path, ios_base::in | ios_base::binary);
		if (!swf_file.good())
		{
			EXC_ARG("SWF file `%s' not found\\n", context.swf_path.c_str());
		}
		
		swf_file.seekg(0, ios_base::end);
		size_t swf_size = swf_file.tellg();
		swf_file.seekg(0, ios_base::beg);
		
		swf_buffer = new char[swf_size];
		swf_file.read(swf_buffer, swf_size);
		swf_file.close();
""", """		size_t swf_size = context.swf_size;
		swf_buffer = new char[swf_size];
		memcpy(swf_buffer, context.swf, swf_size);
""", 1),
    ('#include "../../SWFModernRuntime/include/gradient_ramp.h"', '#include "gradient_ramp.h"', 1),
    ("#include <lzma.h>\n", "", 1), (lzma, "", 1),   # only a SWF packed that way needs it, and the supported one is not
    ("			char* tag_start = cur_pos;\n", "			char* tag_start = cur_pos;\n			context.at_byte((size_t) (cur_pos - swf_buffer), header.file_length);\n", 1),
    # the game's code: counted, not read
    ("				if (!is_as3)\n				{\n					printf(\"DoABC: ignored", """				if (is_as3)
				{
					if (abc_emitter == nullptr) abc_emitter = new abc::AbcEmitter("", abc_symbol_prefix, abc_char_id_base);
					cur_pos = body_start + tag.length;
					break;
				}
				if (!is_as3)
				{
					printf(\"DoABC: ignored""", 1),
    ("tinfo, \"RecompiledABC\");", "tinfo, context.timeline);", 1),
    ("	void SWF::finalizeAbcEmit()", "	void SWF::finalizeAbcEmit(Context& context)", 1),
    ("context.out_script_header = ofstream(context.output_scripts_folder + \"out.h\", ios_base::out);\n", "\n", 1),
    ("context.out_script_defs = ofstream(context.output_scripts_folder + \"script_defs.c\", ios_base::out);\n", "\n", 1),
    ("context.out_script_decls = ofstream(context.output_scripts_folder + \"script_decls.h\", ios_base::out);\n", "\n", 1),
])
patch("include/context.hpp", [
    ("#include <sstream>", "#include <sstream>\n#include <vector>", 1),
    ("		string swf_path;\n", """		string swf_path;
		const unsigned char* swf = nullptr;
		size_t swf_size = 0;
		void (*at_byte)(size_t at, size_t of) = nullptr;   // called at every tag
		std::vector<uint32_t> shape_data, transform_data, path_data;
		string timeline;   // abc_timeline.c
""", 1),
    ("		ofstream out_draws;", "		std::ostringstream out_draws;", 1),
])
TIMELINE = "	                      const std::string& output_folder)"
patch("include/abc/abc_timeline.hpp", [(TIMELINE, TIMELINE.replace("const std::string& output_folder", "std::string& timeline"), 1)])
source = (SRC / "src/abc/abc_timeline.cpp").read_text(encoding="utf-8")
patch("src/abc/abc_timeline.cpp", [
    (source[source.index("	std::ofstream f(output_folder"):source.index("}  // namespace abc")], "	timeline.swap(text);\n}\n\n", 1),
    ("const std::string& output_folder", "std::string& timeline", source.count("const std::string& output_folder")),
    ("		if (ba.bytes.empty()) continue;", "		continue;   // these come straight out of the SWF", 1),
    ("		if (sa.payload.empty()) continue;", "		continue;", 1),
])
