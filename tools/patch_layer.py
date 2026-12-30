"""BBR_LAYER: an object in Flash's "layer" blend mode is painted into a layer of its own, which is then laid over the
stage. The mode is there so that a popup fades as one thing. While it is fully opaque and nothing in it blends in any
other way, laying each part over the stage gives the same picture (laying over is associative), so the layer is left
out. The shop's popups are such objects with about 18 glowing texts: in one layer all of them were painted again when
any part moved (chip 55 ms a picture); on the stage each glow is kept by itself (patch_keep.py).
BBR_LAYER=0 = as before, BBR_LAYER_LOG=1 says why an object keeps its layer. Runs last on avm2_display.c."""

CODE = r'''// tools/patch_layer.py: 1 = nothing drawn below `ext` depends on what is under it in its own layer only.
static int bbr_layer_plain(Avm2Context* ctx, const Avm2DisplayObjectExt* ext)
{
	for (uint32_t i = 0; i < ext->render_len; i++)
	{
		const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, ext->render_list[i]);
		if (e == NULL || !e->visible) continue;
		if (e->blend_mode_id > 2 || e->blend_shader_on || e->is_3d || !bbr_layer_plain(ctx, e)) return 0;
	}
	return 1;
}

static int bbr_layer_not_needed(Avm2Context* ctx, Avm2Object* obj, const Avm2DisplayObjectExt* ext,
                                double parent_alpha, const Avm2Cx* parent_cx)
{
	static int on = -1, log = 0;
	if (on < 0)
	{
		const char* e = getenv("BBR_LAYER");
		on = e == NULL || e[0] != '0';
		e = getenv("BBR_LAYER_LOG");
		log = e != NULL && e[0] == '1';
	}
	if (!on) return 0;
	const char* why = NULL;
	if (ext->blend_mode_id != 2) why = "another mode";
	else if (ext->filter_count > 0 || ext->blend_shader_on || ext->is_3d || g_avm2_w3.on) why = "a filter or 3D";
	else if (avm2_is_bitmap_cached(obj, ext)) why = "cached as a bitmap";
	else if (parent_alpha != 1.0 || ext->alpha_fixed8 != 256 || ext->cx_aa != 0
	         || parent_cx->mult[3] != 1.0f || parent_cx->add[3] != 0.0f) why = "see-through";
	else if (!bbr_layer_plain(ctx, ext)) why = "a blend inside";
	if (log)
	{
		static struct { const void* obj; const char* why; } was[32];
		const u32 k = (u32) ((uintptr_t) obj >> 5) & 31;
		if (was[k].obj != obj || was[k].why != why)
			fprintf(stderr, "[layer] mode %d, %u children: %s\n", ext->blend_mode_id, ext->render_len, why != NULL ? why : "left out");
		was[k].obj = obj; was[k].why = why;
	}
	return why == NULL;
}

'''
SIG = "static void avm2_render_node_in(Avm2Context* ctx, Avm2Object* obj,\n"
OLD = "\t\telse if (blend_layered)\n\t\t{\n\t\t\trenderer_suspend_pass(context);\n"
NEW = ("\t\telse if (blend_layered && bbr_layer_not_needed(ctx, obj, ext, parent_alpha, parent_cx))\n"
       "\t\t\tavm2_render_node(ctx, obj, parent_world, parent_alpha, parent_cx);\n" + OLD)


def apply(rel, text):
    if rel.replace("\\", "/").split("/")[-1] != "avm2_display.c" or "bbr_layer_plain" in text:
        return text
    for a, n in ((SIG, None), (OLD, 1)):
        c = text.count(a)
        assert c == n or n is None and c >= 1, f"patch_layer: {c} of {a[:60]!r}"
    at = text.rindex(SIG)          # the body, after any first mention
    end = text.rfind("#endif\n", 0, at)
    at = end + len("#endif\n") if at - end < 40 else at
    text = text[:at] + CODE + text[at:]
    return text.replace(OLD, NEW)
