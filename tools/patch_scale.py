"""Another picture size while the game runs (winport/win_window.c): at the start of a frame the renderer
takes the new size, sets the surface up again and remakes everything that is as large as the picture. The
stage -> clip space matrix stays, so all is drawn at the real size, and blurs and hairlines already go by
stage_scale. At 720x480 nothing is done. Applied last, to render_webgpu.c's text."""

STAGE = "\t// --- MSAA texture (MSAA_SAMPLES x) ---\n"
FILTER = "\t// --- Filter textures (non-MSAA, RGBA8) ---\n"
FILTER_END = "&fview_desc);\n\tctx->filter_src_view = wgpuTextureCreateView(ctx->filter_src_tex, &fview_desc);\n"
MSAA = "\t// --- Separate MSAA texture for offscreen rendering ---\n"
BLEND = "\t// The offscreen pass needs its OWN depth-stencil (see begin_offscreen_pass).\n"

def once(text, what, at=0):
    n = text.count(what)
    assert n == 1, f"patch_scale: {n} of {what[:60]!r}"
    return text.index(what, at)

def block_end(text, start):   # just past the first "\n\t}\n" after start
    return text.index("\n\t}\n", start) + 4

# Moves text[a:b] into a function of its own, so that it can be run again; the call takes its place.
def take_out(text, a, b, name, before):
    body = text[a:b]
    text = text[:a] + f"\t{name}(ctx);\n" + text[b:]
    at = once(text, before)
    return text[:at] + f"static void {name}(WebGPURenderContext* ctx)\n{{\n{body}}}\n\n" + text[at:]

CODE = r'''
// --- Another picture size (tools/patch_scale.py) -----------------------------
#define SCALE_DROP(view, tex) do { if (view) wgpuTextureViewRelease(view); if (tex) wgpuTextureRelease(tex); (view) = NULL; (tex) = NULL; } while (0)
static void bbr_scale_frame(WebGPURenderContext* ctx)
{
	extern int win_picture_frame(int* w, int* h, float* scale);
	int w = (int) ctx->width, h = (int) ctx->height;
	float scale = ctx->stage_scale;
	if (!win_picture_frame(&w, &h, &scale)) return;
	ctx->width = w;
	ctx->height = h;
	ctx->stage_scale = scale;
	g_win_surf.width = (u32) w;
	g_win_surf.height = (u32) h;
	wgpuSurfaceConfigure(ctx->surface, &g_win_surf);
	if (g_win_spare != NULL) { wgpuTextureRelease(g_win_spare); g_win_spare = NULL; }

	SCALE_DROP(ctx->msaa_view, ctx->msaa_texture);
	SCALE_DROP(ctx->depth_stencil_view, ctx->depth_stencil_texture);
	bbr_stage_textures(ctx);

	// the layers past the first that are painted beside the stage's pass; the first is the context's own
	for (int k = 1; k < SIDE_MAX; k++)
	{
		SCALE_DROP(g_side.set[k].va, g_side.set[k].a);
		SCALE_DROP(g_side.set[k].vsrc, g_side.set[k].src);
	}
	memset(g_side.set, 0, sizeof(g_side.set));
	if (ctx->filter_resources_created)
	{
		SCALE_DROP(ctx->filter_view_a, ctx->filter_tex_a);
		SCALE_DROP(ctx->filter_view_b, ctx->filter_tex_b);
		SCALE_DROP(ctx->filter_src_view, ctx->filter_src_tex);
		SCALE_DROP(ctx->filter_msaa_view, ctx->filter_msaa_texture);
		bbr_filter_textures(ctx);
		bbr_filter_msaa(ctx);
	}
	if (ctx->blend_resources_created)
	{
		SCALE_DROP(ctx->filter_ds_view, ctx->filter_ds_texture);
		bbr_blend_depth(ctx);
	}
	// the rest is made again when next needed
	for (int i = 0; i < (int) (sizeof(ctx->child_layers) / sizeof(ctx->child_layers[0])); i++)
	{
		SCALE_DROP(ctx->child_layers[i].view, ctx->child_layers[i].tex);
		SCALE_DROP(ctx->child_layers[i].msaa_view, ctx->child_layers[i].msaa);
		SCALE_DROP(ctx->child_layers[i].ds_view, ctx->child_layers[i].ds);
	}
	for (int k = 0; k < CHILD_LAYER_MAX; k++) SCALE_DROP(g_nested_b_view[k], g_nested_b_tex[k]);
	SCALE_DROP(g_child_under_view, g_child_under_tex);
	for (int i = 0; i < (int) (sizeof(ctx->pad_sets) / sizeof(ctx->pad_sets[0])); i++) pad_set_release(&ctx->pad_sets[i]);
	for (int i = 0; i < TURNED_LAYER_MAX; i++) turned_layer_release(&g_turned_layers[i]);
#if OVER_ON
	if (g_over.bg) wgpuBindGroupRelease(g_over.bg);
	if (g_over.tex) wgpuTextureRelease(g_over.tex);
	g_over.bg = NULL;
	g_over.tex = NULL;
	g_over.w = g_over.h = 0;
#endif
#if SCN
	scn_events_free();   // the last frame's, for another size
	if (scn_held.bg) wgpuBindGroupRelease(scn_held.bg);
	if (scn_held.t) wgpuTextureRelease(scn_held.t);
	memset(&scn_held, 0, sizeof(scn_held));
#endif
	memset(g_kept_rect, 0, sizeof(g_kept_rect));
	memset(g_keep.valid, 0, sizeof(g_keep.valid));   // no layer of the old size is left unpainted
	memset(&g_quad_src, 0, sizeof(g_quad_src));
	fprintf(stderr, "picture: %dx%d\n", w, h);
}
'''

def apply(text):
    a = once(text, STAGE)
    z = text.index("\n}\n", a) + 1   # the end of create_textures: the MSAA and the depth-stencil block
    text = take_out(text, a, z, "bbr_stage_textures", "static void create_textures(WebGPURenderContext* ctx)\n{")
    a = once(text, FILTER)
    z = once(text, FILTER_END) + len(FILTER_END)
    text = take_out(text, a, z, "bbr_filter_textures", "void render_webgpu_ensure_filter_resources(WebGPURenderContext* ctx)\n{")
    a = once(text, MSAA)
    text = take_out(text, a, block_end(text, a), "bbr_filter_msaa", "void render_webgpu_ensure_filter_resources(WebGPURenderContext* ctx)\n{")
    a = once(text, BLEND)
    text = take_out(text, a, block_end(text, a), "bbr_blend_depth", "static void render_webgpu_ensure_blend_resources(WebGPURenderContext* ctx)\n{")
    open_pass = "void render_webgpu_open_pass(WebGPURenderContext* ctx)\n{\n\tif (!ctx->renderer_ok) return;\n"
    once(text, open_pass)
    text = text.replace(open_pass, "static void bbr_scale_frame(WebGPURenderContext* ctx);\n" + open_pass + "\tbbr_scale_frame(ctx);\n")
    return text + CODE
