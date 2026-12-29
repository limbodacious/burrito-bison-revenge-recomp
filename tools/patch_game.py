"""Fixes applied to an unpacked game bundle before building. Safe to run twice.
usage: python -I patch_game.py BUNDLE_DIR [--silent]
  always:   ContextMenu.builtInItems exists (Main() reads it and stopped there)
  --silent: SoundManager.createSoundObj returns null (until the sound SWF is built in)
  always:   the shop changes (tools/patch_shop.py; BBR_MONEY_BUTTON=1 at run time undoes them)
Prints the changed files and sets their old .o aside so build.py remakes them."""
import sys, pathlib
B = pathlib.Path(sys.argv[1]).resolve(); silent = "--silent" in sys.argv
def patch(rel, pairs, tag):
    f = B / rel; s = f.read_text(encoding="utf-8")
    if tag in s: print("already patched:", rel); return
    for old, new in pairs:
        assert s.count(old) == 1, (rel, s.count(old), old[:60])
        s = s.replace(old, new)
    f.write_text(s, encoding="utf-8", newline="\n")
    o = B / "out/obj" / (f.stem + ".o")
    if o.exists(): o.replace(o.with_suffix(".o.before-patch"))
    print("patched:", rel)
GET = '''// flash.ui.ContextMenu.builtInItems: a plain object per menu, flags default true. BBR-PATCH
static Avm2Value cm_builtinitems_get(Avm2Activation* act)
{
	static const char* const names[] = { "forwardAndBack", "loop", "play", "print",
	                                     "quality", "rewind", "save", "zoom" };
	Avm2Context* ctx = act->ctx;
	Avm2Object* self = act->this_val.kind == AVM2_VALUE_OBJECT
		? act->this_val.u.obj : NULL;
	if (self != NULL)
	{
		Avm2Value* v = avm2_object_find_dynamic(self, "__builtInItems", 14);
		if (v != NULL) return *v;
	}
	Avm2Value items = avm2_op_newobject(act, NULL, 0);
	if (self != NULL)
		avm2_object_set_dynamic(ctx, self, "__builtInItems", 14, items)->dont_enum = 1;
	for (int i = 0; i < 8; i++)
		avm2_object_set_dynamic(ctx, items.u.obj, names[i], (uint32_t) strlen(names[i]),
		                        avm2_bool(true));
	return items;
}

static Avm2Value cm_builtinitems_set(Avm2Activation* act)
{
	if (act->this_val.kind == AVM2_VALUE_OBJECT && act->argc > 0)
		avm2_object_set_dynamic(act->ctx, act->this_val.u.obj, "__builtInItems", 14,
		                        act->args[0])->dont_enum = 1;
	return avm2_undefined();
}

'''
A = "// flash.ui.ContextMenuItem — cosmetic."
R = '''		avm2_builtin_add_getset(ctx, cm, "customItems", cm_customitems_get,
		                        cm_customitems_set);
'''
patch("runtime/src/avm2/avm2_text.c", [(A, GET + A), (R, R + '''		avm2_builtin_add_getset(ctx, cm, "builtInItems", cm_builtinitems_get,
		                        cm_builtinitems_set);
''')], "BBR-PATCH")
L = "runtime/third_party/libtess2/"
for f in ("bucketalloc", "dict", "geom", "mesh", "priorityq", "sweep"):   # they share tess.h
    o = B / "out/obj" / (f + ".o")
    if "BBR-TESSCACHE" not in (B / L / "tess.h").read_text() and o.exists():
        o.replace(o.with_suffix(".o.before-patch"))
E = "\tjmp_buf env;\t\t\t/* place to jump to when memAllocs fail */\n"
patch(L + "tess.h", [(E, E + "\n\tunsigned char *rec;\t/* BBR-TESSCACHE: contours as given */\n\tsize_t recLen, recCap;\n")], "BBR-TESSCACHE")
inc = (pathlib.Path(__file__).parent / "tess_cache.inc").read_text(encoding="utf-8")
G = "int tessGetVertexCount( TESStesselator *tess )"
patch(L + "tess.c", [
    ("void tessAddContour( TESStesselator *tess, int size,", "static void tessAddContourNow( TESStesselator *tess, int size,"),
    ("int tessTesselate( TESStesselator *tess, int windingRule,", "static int tessTesselateNow( TESStesselator *tess, int windingRule,"),
    ("\ttess->mesh = NULL;\n\n\ttess->status = TESS_STATUS_OK;\n", "\ttess->mesh = NULL;\n\ttess->rec = NULL;\n\ttess->recLen = tess->recCap = 0;\n\n\ttess->status = TESS_STATUS_OK;\n"),
    ("\tdeleteBucketAlloc( tess->regionPool );\n", "\tfree( tess->rec );\n\tdeleteBucketAlloc( tess->regionPool );\n"),
    (G, inc.strip("\n") + "\n\n" + G)], "BBR-TESSCACHE")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import patch_shop   # -I leaves it off the path
for rel in patch_shop.FILES:   # no GET MORE MONEY in the shop, share buttons keep their colour
    f = B / rel; s = f.read_text(encoding="utf-8")
    t = patch_shop.apply(rel, s)
    if t == s: print("already patched:", rel); continue
    f.write_text(t, encoding="utf-8", newline="\n"); print("patched:", rel)
if silent:
    H ="\tavm2_setup_locals(loc, 6, act, 28);\n"
    patch("RecompiledABC/abc12_methods.c", [(H, H + "\treturn avm2_null(); // BBR-SILENT\n")], "BBR-SILENT")
else:   # sound is built in: take the mute out again
    f = B / "RecompiledABC/abc12_methods.c"; s = f.read_text(encoding="utf-8"); mute = "\treturn avm2_null(); // BBR-SILENT\n"
    if mute in s: f.write_text(s.replace(mute, ""), encoding="utf-8", newline="\n"); print("unmuted:", f.name)
