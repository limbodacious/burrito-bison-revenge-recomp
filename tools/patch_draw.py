"""Faster drawing for the Windows build: changes to the runtime's render_webgpu.c, used by patch_win.py.
STEPS = (old text, new text), each found exactly once. The picture must not change."""
import re
STEPS = [
 # Layers first. A filter or blend layer used to end the stage's pass and load the whole 4x picture
 # again after it (19 times a frame on the menu, half of the graphics chip's time).
 ("// A new group can get the address of a released one: it must be set all the same.\n", """// --- Layers first (Windows port) ---
// The stage's pass stays open while a filter or blend layer is painted: the layer goes into a command
// list of its own (enc) that runs before the stage's. The stage samples all layers later, so each one
// of a frame has its own textures (set; the first is the context's own). BBR_SIDE=0 turns it off.
#define SIDE_MAX 64
static struct
{
	int on, parked, fresh, used;            // fresh: the open one has no textures yet
	WGPUCommandEncoder enc, main;
	WGPURenderPassEncoder pass;             // the stage's, while parked
	__typeof__(g_rp) rp;                    // and its state
	struct { WGPUTexture a, src; WGPUTextureView va, vsrc; } set[SIDE_MAX];
} g_side = { -1 };

// A new group can get the address of a released one: it must be set all the same.
"""),
 ("		if (g_rp.group_set[i] == bg) g_rp.group_set[i] = NULL;\n",
  "	{\n		if (g_rp.group_set[i] == bg) g_rp.group_set[i] = NULL;\n		if (g_side.rp.group_set[i] == bg) g_side.rp.group_set[i] = NULL;\n	}\n"),
 ("	WGPUCommandBuffer cmd = wgpuCommandEncoderFinish(ctx->encoder, &cmd_desc);\n", """	WGPUCommandBuffer cmds[2]; size_t cmd_n = 0;
	if (g_side.enc != NULL)
	{
		cmds[cmd_n++] = wgpuCommandEncoderFinish(g_side.enc, &cmd_desc);
		wgpuCommandEncoderRelease(g_side.enc);
		g_side.enc = NULL;
	}
	if (g_side.set[0].a != NULL)
	{
		ctx->filter_tex_a = g_side.set[0].a; ctx->filter_view_a = g_side.set[0].va;
		ctx->filter_src_tex = g_side.set[0].src; ctx->filter_src_view = g_side.set[0].vsrc;
	}
	g_side.used = 0;
	WGPUCommandBuffer cmd = wgpuCommandEncoderFinish(ctx->encoder, &cmd_desc);
	cmds[cmd_n++] = cmd;
"""),
 ("	wgpuQueueSubmit(ctx->queue, 1, &cmd);\n	win_submit_ms", "	wgpuQueueSubmit(ctx->queue, cmd_n, cmds);\n	if (cmd_n == 2) wgpuCommandBufferRelease(cmds[0]);\n	win_submit_ms"),
 ("void render_webgpu_suspend_pass(WebGPURenderContext* ctx)\n{\n	if (!ctx->renderer_ok) return;\n#if HQM\n	if (hqm_collecting && ctx->render_pass != NULL) hqm_replay(ctx);   // this stencil is about to be parked\n#endif\n", """static int side_park(WebGPURenderContext* ctx)
{
	if (g_side.on < 0)
	{
		const char* e = getenv("BBR_SIDE");
		g_side.on = !(e != NULL && e[0] == '0');
#if SCN
		if (scn_on()) g_side.on = 0;
#endif
	}
	if (!g_side.on || g_side.parked || g_side.used >= SIDE_MAX || ctx->render_pass == NULL || ctx->offscreen_depth != 0
	    || g_pass_view != NULL || g_nested_filter_level >= 0 || turned_layer_open()) return 0;
	rp_on(ctx->render_pass);
	rp_send();
	g_side.rp = g_rp;
	g_side.pass = ctx->render_pass;
	g_side.main = ctx->encoder;
	if (g_side.enc == NULL) g_side.enc = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);
	ctx->encoder = g_side.enc;
	ctx->render_pass = NULL;
	g_side.parked = g_side.fresh = 1;
	return 1;
}

// The first layer after the stage was parked gets the next textures.
static void side_layer(WebGPURenderContext* ctx)
{
	if (!g_side.parked || !g_side.fresh || ctx->offscreen_depth != 0 || ctx->filter_pad != 0) return;
	g_side.fresh = 0;
	const int k = g_side.used++;
	if (g_side.set[0].a == NULL)
	{
		g_side.set[0].a = ctx->filter_tex_a; g_side.set[0].va = ctx->filter_view_a;
		g_side.set[0].src = ctx->filter_src_tex; g_side.set[0].vsrc = ctx->filter_src_view;
	}
	if (g_side.set[k].a == NULL)
	{
		WGPUTextureDescriptor d = {0};
		d.dimension = WGPUTextureDimension_2D;
		d.size = (WGPUExtent3D){(u32) ctx->width, (u32) ctx->height, 1};
		d.format = ctx->surface_format;
		d.mipLevelCount = d.sampleCount = 1;
		d.usage = WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_TextureBinding | WGPUTextureUsage_CopyDst | WGPUTextureUsage_CopySrc;
		g_side.set[k].a = wgpuDeviceCreateTexture(ctx->device, &d);
		g_side.set[k].src = wgpuDeviceCreateTexture(ctx->device, &d);
		g_side.set[k].va = wgpuTextureCreateView(g_side.set[k].a, NULL);
		g_side.set[k].vsrc = wgpuTextureCreateView(g_side.set[k].src, NULL);
	}
	ctx->filter_tex_a = g_side.set[k].a; ctx->filter_view_a = g_side.set[k].va;
	ctx->filter_src_tex = g_side.set[k].src; ctx->filter_src_view = g_side.set[k].vsrc;
}

// Back to the stage's pass. 0: the pass has to be opened again, the layer needs a copy of the stage so far.
static int side_back(WebGPURenderContext* ctx)
{
	if (!g_side.parked || ctx->offscreen_depth != 0 || g_nested_filter_level >= 0 || turned_layer_open()) return 0;
	g_side.parked = 0;
	ctx->encoder = g_side.main;
	ctx->render_pass = g_side.pass;
	g_rp = g_side.rp;
	if (!g_backdrop_due) return 1;
	wgpuRenderPassEncoderEnd(ctx->render_pass);
	wgpuRenderPassEncoderRelease(ctx->render_pass);
	ctx->render_pass = NULL;
	return 0;
}

static void pass_stop(WebGPURenderContext* ctx);
void render_webgpu_suspend_pass(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
#if HQM
	if (hqm_collecting && ctx->render_pass != NULL) hqm_replay(ctx);   // this stencil is about to be parked
#endif
	if (!side_park(ctx)) pass_stop(ctx);
}

static void pass_stop(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
#if HQM
	if (hqm_collecting && ctx->render_pass != NULL) hqm_replay(ctx);
#endif
"""),
 ("	pad_finish(ctx);\n	backdrop_copy(ctx);\n", """	pad_finish(ctx);
	if (side_back(ctx))
	{
		note_pass_target(NULL, NULL, NULL);
		restore_draw_pipeline(ctx);
		wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 0, ctx->vertex_storage_bg, 0, NULL);
		wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 2, ctx->fragment_sampler_bg, 0, NULL);
		HQM_BIND_NONE(ctx);
		wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 1, ctx->vertex_uniform_bg, 0, NULL);
		return;
	}
	backdrop_copy(ctx);
"""),
 ("	render_webgpu_ensure_blend_resources(ctx);\n	{\n		int P = ctx->filter_pad_request;\n",
  "	render_webgpu_ensure_blend_resources(ctx);\n	side_layer(ctx);\n	{\n		int P = ctx->filter_pad_request;\n"),
 # A layer that had others inside it was blurred over the whole screen (most of the shop), as only one area was kept.
 # Now each open layer has its own: what it drew itself and what its children put into it, with the filters' reach.
 # A child without textures of its own (see begin_offscreen_pass) still makes every open layer whole.
 # BBR_NEST=0: a layer with another inside it is blurred whole, as before.
 ("coloured geometry goes through render_webgpu_draw_shape. Anything else that\n// paints into an open capture (a blend group, a nested filter, a turned layer), a\n// perspective matrix, or a vertex without a CPU copy sets `full`: no limit.\n",
  "coloured geometry goes through render_webgpu_draw_shape. Whatever else paints into\n// an open capture (a blend group, a nested filter, a turned layer) adds the box it is\n// drawn in. A perspective matrix or a vertex without a CPU copy sets `full`: no limit.\n// g_ext_cap has the captures that are open, by offscreen_depth; g_ext the one closed last.\n"),
 ("static int g_ext_blind;", "static __typeof__(g_ext) g_ext_cap[32], g_ext_cap_turned[32];   // the second: put aside for a turned layer\nstatic int g_ext_child_opens;   // the depth begin_child_layer opens a layer at\nstatic int g_ext_blind;"),
 ("""// Something other than draw_shape paints into the open capture.
static void filter_ext_spoil(void)
{
	if (g_ext.on) g_ext.full = 1;
}
""", """static int ext_nest_on(void)
{
	static int on = -1;
	if (on < 0)
	{
		const char* e = getenv("BBR_NEST");
		on = !(e != NULL && atoi(e) == 0);
#if SCN
		if (scn_on()) on = 0;   // the scene follows layers in its own way
#endif
	}
	return on;
}

// The open capture that is painted into; NULL = none, or its rect does not matter any more.
static __typeof__(g_ext)* ext_cap_open(const WebGPURenderContext* ctx)
{
	const int d = ctx->offscreen_depth;
	return d < 1 || d > 31 || g_ext_cap[d].full ? NULL : &g_ext_cap[d];
}

static void ext_cap_add(__typeof__(g_ext)* e, double x0, double y0, double x1, double y1)
{
	if (e == NULL || e->full) return;
	if (!(x0 > -1.0e6 && y0 > -1.0e6 && x1 < 1.0e6 && y1 < 1.0e6)) { e->full = 1; return; }
	if (e->empty || x0 < e->x0) e->x0 = x0;
	if (e->empty || y0 < e->y0) e->y0 = y0;
	if (e->empty || x1 > e->x1) e->x1 = x1;
	if (e->empty || y1 > e->y1) e->y1 = y1;
	e->empty = 0;
}

static void ext_all_full(void)
{
	for (int i = 0; i < 32; i++) g_ext_cap[i].full = 1;
}

// The layer closed last is drawn, its rect grown by (gx, gy), into the capture that is open.
static void filter_ext_into(const WebGPURenderContext* ctx, double gx, double gy)
{
	__typeof__(g_ext)* e = ext_cap_open(ctx);
	if (e == NULL) return;
	if (g_ext.full) e->full = 1;
	else if (!g_ext.empty) ext_cap_add(e, floor(g_ext.x0 - gx), floor(g_ext.y0 - gy), ceil(g_ext.x1 + gx), ceil(g_ext.y1 + gy));
}
"""),
 ("	if (!g_ext.on || g_ext.full || n == 0) return;\n	const u32* v;\n",
  "	__typeof__(g_ext)* const cap = ext_cap_open(ctx);\n	if (cap == NULL || n == 0) return;\n	const u32* v;\n"),
 ("	    || hairline_xform[(size_t) transform_id * 16 + 15] != 1.0f)\n	{\n		g_ext.full = 1;\n",
  "	    || hairline_xform[(size_t) transform_id * 16 + 15] != 1.0f)\n	{\n		cap->full = 1;\n"),
 ("			if (!isfinite(p[0]) || !isfinite(p[1])) { g_ext.full = 1; return; }\n", "			if (!isfinite(p[0]) || !isfinite(p[1])) { cap->full = 1; return; }\n"),
 ("		filter_ext_add(x - m, y - m, x + m, y + m);\n", "		ext_cap_add(cap, x - m, y - m, x + m, y + m);\n"),
 ("static void draw_in_box(WebGPURenderContext* ctx, const int box[4])\n{\n",
  "static void draw_in_box(WebGPURenderContext* ctx, const int box[4])\n{\n	ext_cap_add(ext_cap_open(ctx), box[0], box[1], box[2], box[3]);\n"),
 ("	child_layer_swap(ctx, level);\n	int saved_pad_request = ctx->filter_pad_request;\n",
  "	child_layer_swap(ctx, level);\n	g_ext_child_opens = ctx->offscreen_depth;   // child_layer_open is raised after it\n	int saved_pad_request = ctx->filter_pad_request;\n"),
 ("""	// A capture opened inside another one, and what is left of the outer one, keep
	// the whole layer.
	g_ext.full = ctx->offscreen_depth != 0 || g_ext_blind || !filter_bounds_on();
	g_ext.empty = 1;
	g_ext.on = 1;
""", """	// A capture opened inside another one: begin_child_layer and begin_nested_filter have put the
	// textures of the outer one aside. Any other wipes them, and no rect holds for the outer ones.
	const int up = ctx->offscreen_depth;
	if (up > 0 && !(ext_nest_on() && (g_ext_child_opens == up || ctx->child_layer_open == up))) ext_all_full();
	g_ext_child_opens = 0;
	g_ext.full = up >= 30 || g_ext_blind || !filter_bounds_on();
	g_ext.empty = 1;
	g_ext.on = 1;
	if (up < 31) g_ext_cap[up + 1] = g_ext;
"""),
 ("	g_ext.on = 0;\n	if (ctx->offscreen_depth > 0) ctx->offscreen_depth--;\n",
  "	if (ctx->offscreen_depth >= 1 && ctx->offscreen_depth <= 31) g_ext = g_ext_cap[ctx->offscreen_depth];\n	else g_ext.full = 1;\n	if (g_ext_blind) g_ext.full = 1;\n	g_ext.on = 0;\n	if (ctx->offscreen_depth > 0) ctx->offscreen_depth--;\n"),
 ("	filter_ext_spoil();\n	if (params[0] != 0.0f || params[1] != 0.0f) g_ext.full = 1;   // no caller moves the layer\n",
  "	if (params[0] != 0.0f || params[1] != 0.0f) g_ext.full = 1;   // no caller moves the layer\n	filter_ext_into(ctx, 1.0, 1.0);\n"),
 ("	filter_ext_spoil();\n	const double gx = ceil(fabs((double) blur_off_x) * ctx->width) + 1.0, gy = ceil(fabs((double) blur_off_y) * ctx->height) + 1.0;\n",
  "	const double gx = ceil(fabs((double) blur_off_x) * ctx->width) + 1.0, gy = ceil(fabs((double) blur_off_y) * ctx->height) + 1.0;\n	filter_ext_into(ctx, gx, gy);\n"),
 # the masked object was closed last: where it has nothing, nothing is drawn
 ("""	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, ctx->alpha_mask_pipeline);
	wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 0, bg, 0, NULL);
	HQM_BIND(ctx->render_pass, 1, hqm_group(ctx));
	wgpuRenderPassEncoderSetStencilReference(ctx->render_pass, ctx->mask_ref);
	wgpuRenderPassEncoderDraw(ctx->render_pass, 6, 1, 0, 0);
""", """	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, ctx->alpha_mask_pipeline);
	wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 0, bg, 0, NULL);
	HQM_BIND(ctx->render_pass, 1, hqm_group(ctx));
	wgpuRenderPassEncoderSetStencilReference(ctx->render_pass, ctx->mask_ref);
	if (ext_cap_open(ctx) != NULL) ext_cap_open(ctx)->full = 1;
	const int cut = ctx->offscreen_depth == 0 && ext_nest_on() && filter_ext_scissor(ctx, ctx->render_pass, 1.0, 1.0);
	wgpuRenderPassEncoderDraw(ctx->render_pass, 6, 1, 0, 0);
	if (cut) filter_ext_unscissor(ctx);
"""),
 # a turned layer: with filters its depths start again at 0; without, its own paint is not in the outer layer's px
 ("	ctx->offscreen_depth++;\n	if (filters)\n	{\n		// The bitmap is a stage of its own.\n",
  "	ctx->offscreen_depth++;\n	if (filters) memcpy(g_ext_cap_turned, g_ext_cap, sizeof(g_ext_cap));\n	else if (ctx->offscreen_depth <= 31) g_ext_cap[ctx->offscreen_depth].full = 1;\n	if (filters)\n	{\n		// The bitmap is a stage of its own.\n"),
 ("	g_ext.full = 1;   // a capture inside the bitmap has replaced the rect\n",
  "	g_ext.full = 1;   // a capture inside the bitmap has replaced the rect\n	if (g_turned.filters) memcpy(g_ext_cap, g_ext_cap_turned, sizeof(g_ext_cap));\n	if (!ext_nest_on() && ext_cap_open(ctx) != NULL) ext_cap_open(ctx)->full = 1;\n"),
 ("	                        (double) filter_tex_h(ctx), q)) return;\n",
  "	                        (double) filter_tex_h(ctx), q)) return;\n	ext_cap_add(ext_cap_open(ctx), q[12] - 1.0, q[13] - 1.0, q[14] + 1.0, q[15] + 1.0);   // its box in the target\n"),
 # A shape's right edge is the same for each of its fills: it was searched again for every one (flight: 3/4 of a slow frame).
 ("""	double right = -1.0e6;
	for (u32 i = 0; i < n; i++)
		if (path[i][0] == 2.0f || path[i][0] == 4.0f || path[i][0] == 5.0f)
			right = fmax(right, k[0] * path[i][1] + k[1] * path[i][2] + k[2]);
""", """	static struct { const float (*path)[3]; u32 n; double k[3], right; } was;
	if (was.path != path || was.n != n || memcmp(was.k, k, sizeof(was.k)) != 0)
	{
		double r = -1.0e6;
		for (u32 i = 0; i < n; i++)
			if (path[i][0] == 2.0f || path[i][0] == 4.0f || path[i][0] == 5.0f)
				r = fmax(r, k[0] * path[i][1] + k[1] * path[i][2] + k[2]);
		was.path = path; was.n = n; memcpy(was.k, k, sizeof(was.k)); was.right = r;
	}
	const double right = was.right;
"""),
 # The cache of finished shapes: bigger, and when full the oldest go, not all of them at once.
 ("#define HQS_KEPT_SLOTS 4096 ", "#define HQS_KEPT_SLOTS 16384 "),
 ("#define HQS_KEPT_MAX (48u << 20)", "#define HQS_KEPT_MAX (192u << 20)"),
 ("* 0x9E3779B97F4A7C15ull) >> 52];\n}\nstatic HqsKept* hqs_find(", "* 0x9E3779B97F4A7C15ull) >> 50];\n}\nstatic HqsKept* hqs_find("),
 ("""		for (int i = 0; i < HQS_KEPT_SLOTS; i++) free(hqs_kept[i].v);
		memset(hqs_kept, 0, HQS_KEPT_SLOTS * sizeof(HqsKept));
		hqs_kept_bytes = 0;
		if (bytes > HQS_KEPT_MAX) return;
""", """		if (bytes > HQS_KEPT_MAX / 4) return;
		for (u32 age = 1024; hqs_kept_bytes > HQS_KEPT_MAX / 4 * 3; age /= 4)
		{
			for (int i = 0; i < HQS_KEPT_SLOTS; i++)
			{
				HqsKept* o = &hqs_kept[i];
				if (o->v == NULL || (age != 0 && hqs_clock - o->used < age)) continue;
				hqs_kept_bytes -= (o->n + o->rn) * 16 + o->sn * 4;
				free(o->v);
				memset(o, 0, sizeof(*o));
			}
			if (age == 0) break;
		}
"""),
 # A finished shape that is drawn again keeps its place in the vertex buffer: the menu sent 8 MB of unchanged
 # points in every frame. HQS_HOME vertices at the front hold them; when that is full the next frame starts it again.
 ("#define DYN_VTX_START 262144u", "#define DYN_VTX_START 2097152u"),
 ("(edge_scan_on() ? 2097152u : 262144u)", "4194304u"),   # the same without edge smoothing: at 262144 a full screen of text ran out and lost letters
 ("static int dyn_vtx_old_buf_n = 0;\n", """static int dyn_vtx_old_buf_n = 0;
#define HQS_HOME 1048576u
static u32 hqs_home_used = 0, hqs_home_gen = 1;
static int hqs_home_full = 0;
"""),
 ("	ctx->dynamic_vertex_used = 0;\n", """	ctx->dynamic_vertex_used = dyn_vtx_cap > HQS_HOME ? HQS_HOME : 0;
	if (hqs_home_full) { hqs_home_full = 0; hqs_home_used = 0; hqs_home_gen++; }
"""),
 ("u32 made, used; u8 bad, soup; } HqsKept;", "u32 made, used, home, home_gen; u8 bad, soup; } HqsKept;\nstatic HqsKept* hqs_last_kept = NULL;   // what hqs_find_at found last"),
 ("	HQS_COUNT(e, near);\n	return e;\n", "	HQS_COUNT(e, near);\n	hqs_last_kept = e;\n	return e;\n"),
 ("""	if ((rn != 0 && ctx->dyn_vtx_staging == NULL) || !dyn_vtx_room(ctx, n + rn)) return 0;
	const u32 base = ctx->dynamic_vertex_base + ctx->dynamic_vertex_used;
""", """	HqsKept* home = hqs_last_kept;
	if (home != NULL && (home->v != v || home->n != n || home->rn != rn || home->made == hqs_clock)) home = NULL;
	if (home != NULL && home->home_gen == hqs_home_gen) { *offset = home->home; return 1; }
	if (dyn_vtx_cap <= HQS_HOME || ctx->dyn_vtx_staging == NULL) home = NULL;
	// one vertex stays free between this part and the frame's own: "the last one gives its room back"
	if (home != NULL && hqs_home_used + n + rn >= HQS_HOME) { hqs_home_full = 1; home = NULL; }
	if ((rn != 0 && ctx->dyn_vtx_staging == NULL) || (home == NULL && !dyn_vtx_room(ctx, n + rn))) return 0;
	const u32 base = ctx->dynamic_vertex_base + (home != NULL ? hqs_home_used : ctx->dynamic_vertex_used);
"""),
 ("""	ctx->dynamic_vertex_used += (u32) (n + rn);
	*offset = base;
""", """	if (home != NULL) { home->home = base; home->home_gen = hqs_home_gen; hqs_home_used += (u32) (n + rn); }
	else ctx->dynamic_vertex_used += (u32) (n + rn);
	*offset = base;
"""),
 # What lies outside the window is not drawn. The game parks scenery 850000 px to the right: it was scanned,
 # sent and drawn in every frame.
 ("void render_webgpu_draw_shape(WebGPURenderContext* ctx, size_t offset,\n", """static int shape_off_stage(const WebGPURenderContext* ctx, size_t offset, size_t n, u32 transform_id)
{
	static struct { const void* data; size_t offset, n; float b[4]; } memo[4096];
	double k[7];
	if (n == 0 || offset >= ctx->dynamic_vertex_base || ctx->shape_data == NULL || ctx->offscreen_depth != 0 || g_pass_view != NULL
	    || g_nested_filter_level >= 0 || turned_layer_open() || hqm_collecting
	    || !stroke_device_affine(ctx, transform_id, k, NULL) || hairline_xform[(size_t) transform_id * 16 + 15] != 1.0f) return 0;
	__typeof__(memo[0])* m = &memo[(offset / 3 * 31 + n) % 4096];
	if (m->data != ctx->shape_data || m->offset != offset || m->n != n)
	{
		const u32* v = (const u32*) ctx->shape_data + offset * 4;
		float b[4] = { INFINITY, INFINITY, -INFINITY, -INFINITY };
		for (size_t i = 0; i < n; i++)
		{
			float p[2];
			memcpy(p, v + i * 4, sizeof(p));
			if (!isfinite(p[0]) || !isfinite(p[1])) return 0;
			for (int c = 0; c < 2; c++) { if (p[c] < b[c]) b[c] = p[c]; if (p[c] > b[2 + c]) b[2 + c] = p[c]; }
		}
		m->data = ctx->shape_data; m->offset = offset; m->n = n; memcpy(m->b, b, sizeof(b));
	}
	const int size[2] = { (int) ctx->width, (int) ctx->height };
	for (int c = 0; c < 2; c++)
	{
		const double* q = k + 3 * c;
		const double lo = fmin(q[0] * m->b[0], q[0] * m->b[2]) + fmin(q[1] * m->b[1], q[1] * m->b[3]) + q[2];
		const double hi = fmax(q[0] * m->b[0], q[0] * m->b[2]) + fmax(q[1] * m->b[1], q[1] * m->b[3]) + q[2];
		if (hi < -16.0 || lo > size[c] + 16.0) return 1;   // 16: a thin line is drawn wider than it is
	}
	return 0;
}

void render_webgpu_draw_shape(WebGPURenderContext* ctx, size_t offset,
"""),
 ("""		if (hqs_on() && ctx->mask_capture_depth == 0)
		{
			hqs_restage(""", """		if (ctx->mask_capture_depth == 0 && shape_off_stage(ctx, range, num_verts, transform_id)) return;
		if (hqs_on() && ctx->mask_capture_depth == 0)
		{
			hqs_restage("""),
 # Scaled pictures too, not only turned ones: with one sample a pixel nothing else softens their edges.
 # At 1:1 one sample is right as it is: Flash snaps a Bitmap there to whole pixels (pixelSnapping "auto").
 ("			else if (high && !straight && ctx->mask_capture_depth == 0\n", "			else if (high && (!straight || PHYS_SAMPLES == 1) && ctx->mask_capture_depth == 0\n"),
 # The usual blur pass reads two texels at a time: halfway between them the sampler gives their mean, and round()
 # takes it back to whole levels, so the sum is the same and there are half as many reads.
 (r"""	"  for (var t = -m; t <= m; t = t + 1) { sum += textureLoad(in_tex, clamp(p + d * t, vec2i(0), last), 0); }\n"
""", r"""	"  if (m >= 0) { sum += textureLoad(in_tex, clamp(p + d * m, vec2i(0), last), 0); }\n"
	"  let between = (vec2f(p) + vec2f(0.5) + 0.5 * vec2f(d)) / vec2f(dims);\n"
	"  let step = vec2f(d) / vec2f(dims);\n"
	"  for (var t = -m; t < m; t = t + 2) { sum += round(textureSampleLevel(in_tex, in_samp, between + step * f32(t), 0.0) * 510.0) / 255.0; }\n"
"""),
 # The smoothing step only scans 4096 px around a shape's own origin. In fullscreen the giant doors' boxes are wider:
 # their right gate was cut off. A shape whose origin is that far away is scanned around a nearer point, a multiple
 # of 4096 px from its origin, which is part of the key it is kept under.
 ("// The device affine of a slot: kd as drawn (px), k on the 4 x 4 grid.\n", "static int bbr_whole = 0;   // 1: the next shape is placed on a whole pixel\nstatic int bbr_hqs_far[2];   // px between the shape's origin and the point it is scanned around\nstatic int bbr_far_on(void) { static int on = -1; if (on < 0) { const char* e = getenv(\"BBR_FAR\"); on = !(e != NULL && *e == '0'); } return on; }   // BBR_FAR=0, a test: far shapes as before\n// The device affine of a slot: kd as drawn (px), k on the 4 x 4 grid.\n"),
 ("	if (hqs_on() == 2 && fabs(kd[2]) < 1.0e6 && fabs(kd[5]) < 1.0e6)\n", "	if (hqs_on() == 2 && fabs(kd[2]) < (bbr_far_on() ? 1.0e6 : 2500.0) && fabs(kd[5]) < (bbr_far_on() ? 1.0e6 : 2500.0))\n"),
 ("	hqs_phase[0] = hqs_phase[1] = 0;\n	lqs_stage_o", "	hqs_phase[0] = hqs_phase[1] = 0;\n	bbr_hqs_far[0] = bbr_hqs_far[1] = 0;\n	lqs_stage_o"),
 ("			hqs_frame[c] = q >> 2;\n			hqs_phase[c] = q & 3;\n			kd[2 + 3 * c] -= hqs_frame[c];\n", """			if (bbr_whole)
			{
				const int near = (q + 2) & ~3;
				kd[2 + 3 * c] = (near + lqs_stage_o[c]) / 4.0;
				hqs_frame[c] = near >> 2;
				hqs_phase[c] = 0;
			}
			else
			{
				hqs_frame[c] = q >> 2;
				hqs_phase[c] = q & 3;
			}
			if (bbr_far_on() && (hqs_frame[c] > 4096 || hqs_frame[c] + 4096 < (int) (c ? ctx->height : ctx->width)))
			{
				bbr_hqs_far[c] = hqs_frame[c] & ~4095;
				hqs_frame[c] &= 4095;
			}
			kd[2 + 3 * c] -= hqs_frame[c];
"""),
 # Walls, stands and ground were scanned again for each of the 16 places a shape can have inside a pixel. One of them
 # (209223 corners) takes 0.19 s and 16 MB each time, more than is kept: 2 to 20 pictures a second in flight. Shapes with
 # a picture in them and very large ones move by whole pixels.
 ("// render_webgpu_draw_shape's pass for a TIMELINE draw: as lowq_scan_restage,\n", """#define BBR_WHOLE_LARGE 15000   // corners
// 1 = a shape with a picture in it, or a very large one (BBR_WHOLE=0, a test: moved by quarter pixels as before).
static int bbr_has_picture(const WebGPURenderContext* ctx, size_t offset, size_t n)
{
	static struct { size_t at, n; int yes; } known[1024];
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_WHOLE"); on = !(e != NULL && *e == '0'); }
	if (!on || n == 0 || (offset + n) * 16 > ctx->shape_data_size) return 0;
	const size_t slot = (offset / 3 * 2654435761u >> 7) & 1023;
	if (known[slot].at != offset || known[slot].n != n)
	{
		const u32* v = (const u32*) ctx->shape_data + offset * 4;
		int yes = n >= BBR_WHOLE_LARGE;
		for (size_t i = 0; i < n && !yes; i += 3) yes = (v[i * 4 + 2] & 0xF0u) == 0x40u;
		known[slot].at = offset; known[slot].n = n; known[slot].yes = yes;
	}
	return known[slot].yes;
}

// render_webgpu_draw_shape's pass for a TIMELINE draw: as lowq_scan_restage,
"""),
 ("	if (!hqs_affine(ctx, transform_id, kd, k, &scale)) return;\n", """	bbr_whole = bbr_has_picture(ctx, offset, nv);
	const int placed = hqs_affine(ctx, transform_id, kd, k, &scale);
	if (!placed) { bbr_whole = 0; return; }
"""),
 # Their curves are stepped in the stage's floats, which asked for another scan at every place where a wall crosses a
 # power of two: 0.2 seconds each. The ties it settles are a sixteenth of a pixel.
 ("	const HqsKept* kept = hqs_find_at(h, hqs_frame, kd);\n", "	const HqsKept* kept = hqs_find_at(h, hqs_frame, kd);\n	bbr_whole = 0;\n"),
 ("		if (tag != e->tag)\n		{\n			hqs_hash(h, &tag", "		if (tag != e->tag && !bbr_whole)\n		{\n			hqs_hash(h, &tag"),
 # BBR_SCANLOG=1, a test: which shapes had to be scanned in play, and how long it took.
 ("	hqs_keep(h, scanned ? hqs_vn : 0, !scanned, soup ? kd : NULL);\n", """	hqs_keep(h, scanned ? hqs_vn : 0, !scanned, soup ? kd : NULL);
	{
		static int log = -1;
		if (log < 0) log = getenv("BBR_SCANLOG") != NULL;
		const double ms = (double) (SDL_GetTicksNS() - bbr_scan_from) / 1e6;
		if (log && ms > 5.0) fprintf(stderr, "[scan] %.0f ms: shape %zu, %zu corners, scale %.4f %.4f, frame %d %d far %d %d phase %d %d, picture %d, soup %d, %zu KB, kept %zu MB\\n",
			ms, offset, nv, kd[0] * 20.0, kd[4] * 20.0, hqs_frame[0], hqs_frame[1], bbr_hqs_far[0], bbr_hqs_far[1], hqs_phase[0], hqs_phase[1],
			bbr_has_picture(ctx, offset, nv), soup, (hqs_vn + hqs_rn) * 16 >> 10, hqs_kept_bytes >> 20);
	}
"""),
 ("	// Pieces that are not scanned come from the stroke pass's copy.\n	const u32 used", "	const Uint64 bbr_scan_from = SDL_GetTicksNS();\n	// Pieces that are not scanned come from the stroke pass's copy.\n	const u32 used"),
 ("q[2] = hqs_phase[0]; q[5] = hqs_phase[1]; }", "q[2] = hqs_phase[0] + 4.0 * bbr_hqs_far[0]; q[5] = hqs_phase[1] + 4.0 * bbr_hqs_far[1]; }"),
]

def apply(s):
    # inside the renderer the stage is copied or left for good: only the display code's layers are parked
    n = s.count("\trender_webgpu_suspend_pass(ctx);\n"); assert n == 6, n
    s = s.replace("\trender_webgpu_suspend_pass(ctx);\n", "\tpass_stop(ctx);\n")
    s = s.replace("static void rp_send(void)\n", "static void pass_stop(WebGPURenderContext* ctx);\nstatic void rp_send(void)\n", 1)
    for old, new in STEPS:
        assert s.count(old) == 1, f"patch_draw: {s.count(old)} of {old[:70]!r}"
        s = s.replace(old, new)
    return one_sample(mask_only(s))

def mask_only(s):
    # Clips need the stencil only, but each target had a depth buffer as well that every pass cleared, never read:
    # the clears cost time, and depth clears are what hangs Intel's graphics chips of this age (events 4101).
    # The paint count alone compares depths; it keeps its own buffer.
    a = s.index("static void cnt_flag("); b = s.index("paint_count_pass", a)
    cut = lambda t: re.subn(r"\t+(?:ds_att|ds)\.depth(?:LoadOp|StoreOp|ClearValue) = [^\n]*\n", "", t)
    (x, n), (y, m) = cut(s[:a]), cut(s[b:])
    s = x + s[a:b] + y
    both, one = "WGPUTextureFormat_Depth24PlusStencil8", "WGPUTextureFormat_Stencil8"
    k = s.count(both); s = s.replace(both, one)
    for old, new in (("\t\tds_count.depthWriteEnabled = true;\n", "\t\tds_count.format = " + both + ";\n\t\tds_count.depthWriteEnabled = true;\n"),
                     ("\tds.stencilFront.compare = WGPUCompareFunction_LessEqual;   // 2 <= the count\n", "\tds.format = " + both + ";\n\tds.stencilFront.compare = WGPUCompareFunction_LessEqual;   // 2 <= the count\n")):
        assert s.count(old) == 1, old
        s = s.replace(old, new)
    i = s.index('td.label = WGPU_LABEL("paint_count");'); j = s.index(one, i); s = s[:j] + both + s[j + len(one):]
    print("mask only:", n, m, k)
    return s

def one_sample(s):
    # The shader computes every edge itself, so four samples a pixel only cost time (0.5 ms for each layer on
    # the slow test PC). MSAA_SAMPLES still picks the look of Flash's high quality.
    # To compare with the old way, compile with PHYS_SAMPLES=4.
    s, n = re.subn(r"((?:sampleCount|multisample\.count) = )MSAA_SAMPLES;", r"\1PHYS_SAMPLES;", s)
    s, m = re.subn(r"#if MSAA_SAMPLES == 1(\n(?:\t\(void\)msaa_view;\n|\t//.*\n)?\tcolor_att\.view = )", r"#if PHYS_SAMPLES == 1\1", s)
    assert (n, m) == (16, 6), (n, m)
    old = "#define MSAA_SAMPLES 4\n#endif\n"
    assert s.count(old) == 1
    return s.replace(old, old + "#ifndef PHYS_SAMPLES\n#define PHYS_SAMPLES 1\n#endif\n")

# avm2_cpu_raster.c, BitmapData.draw: the arena paints its whole scenery once per tile while loading.
RASTER = [
 # a shape that misses the bitmap changes nothing (16: a thin line is painted wider than its triangles)
 ("""#ifdef CPU_LOWQ_SCAN
		if (!edge_scan_on())
#endif
		cpu_aa_begin(buf, W, H, bb[0]""", """		if (bb[2] < -16.0 || bb[3] < -16.0 || bb[0] > W + 16.0 || bb[1] > H + 16.0) return;
#ifdef CPU_LOWQ_SCAN
		if (!edge_scan_on())
#endif
		cpu_aa_begin(buf, W, H, bb[0]""", 1),
 # the bands of a big painting are shared out over the processor's threads, each with its own copy of the paths
 # (a gradient remembers where it was) and its own coverage table
 ("""	const size_t w = (size_t) (x1 - x0), stride = 4 * w, need = stride * 4 * HIGH_BAND;
	if (g_high.own_cap < need)
	{
		uint16_t* p = (uint16_t*) realloc(g_high.own, need * sizeof(uint16_t));
		if (p == NULL) return;
		g_high.own = p;
		g_high.own_cap = need;
	}
	for (int band = y0; band < y1; band += HIGH_BAND)
	{
""", """	HighJob job = { n, W, x0, y0, x1, y1, buf };
	const int bands = (y1 - y0 + HIGH_BAND - 1) / HIGH_BAND;
	if ((size_t) (x1 - x0) * (size_t) (y1 - y0) >= 16384) bbr_jobs(bands, cpu_high_band, &job);
	else for (int i = 0; i < bands; i++) cpu_high_band(&job, i);
}

static void cpu_high_band(void* arg, int which)
{
	const HighJob* job = (const HighJob*) arg;
	const int n = job->n, W = job->W, x0 = job->x0, y0 = job->y0, x1 = job->x1, y1 = job->y1;
	uint32_t* buf = job->buf;
	const size_t w = (size_t) (x1 - x0), stride = 4 * w, need = stride * 4 * HIGH_BAND;
	static _Thread_local uint16_t* own; static _Thread_local size_t own_cap;
	static _Thread_local HighItem* it; static _Thread_local int it_cap;
	if (own_cap < need)
	{
		uint16_t* p = (uint16_t*) realloc(own, need * sizeof(uint16_t));
		if (p == NULL) return;
		own = p;
		own_cap = need;
	}
	if (it_cap < n)
	{
		HighItem* p = (HighItem*) realloc(it, (size_t) n * sizeof(HighItem));
		if (p == NULL) return;
		it = p;
		it_cap = n;
	}
	memcpy(it, g_high.it, (size_t) n * sizeof(HighItem));
	const int band = y0 + which * HIGH_BAND;
	{
""", 1),
 ("""// Paints what waits.
static void cpu_high_flush(void)
""", """typedef struct { int n, W, x0, y0, x1, y1; uint32_t* buf; } HighJob;
static void cpu_high_band(void* arg, int which);
extern void bbr_jobs(int n, void (*f)(void*, int), void* arg);   // winport/win_jobs.c
// Paints what waits.
static void cpu_high_flush(void)
""", 1),
 # the same picture painted again on an empty bitmap is copied: the arena draws many twice, and all on every visit
 ("""void avm2_cpu_raster_shape(uint32_t* buf, int W, int H, int transparent,
                           uint32_t vert_offset, uint32_t vert_count,
                           double wa, double wb, double wc, double wd,
                           double wtx, double wty, double node_alpha)
{
	(void) transparent;  // blending uses true source alpha; see header note.
	if (buf == NULL || W <= 0 || H <= 0 || vert_count < 3) return;
	if (node_alpha <= 0.0) return;
""", """typedef struct { double w[7]; uint32_t off, count; int W, H, aa, cut, avm1, pad; } ArtKey;
static struct { ArtKey k; uint32_t* px; unsigned used; } g_art[128];
static size_t g_art_bytes; static unsigned g_art_clock;
#define ART_MAX ((size_t) 96 << 20)
static void raster_shape(uint32_t* buf, int W, int H, int transparent, uint32_t vert_offset, uint32_t vert_count,
                         double wa, double wb, double wc, double wd, double wtx, double wty, double node_alpha);
void avm2_cpu_raster_shape(uint32_t* buf, int W, int H, int transparent,
                           uint32_t vert_offset, uint32_t vert_count,
                           double wa, double wb, double wc, double wd,
                           double wtx, double wty, double node_alpha)
{
	if (buf == NULL || W <= 0 || H <= 0 || vert_count < 3) return;
	const size_t n = (size_t) W * (size_t) H, bytes = n * sizeof(uint32_t);
	int blank = n >= 65536 && bytes <= ART_MAX / 4 && g_high.n == 0 && g_high.open == 0 && g_high.crops == 0;
	for (size_t i = 0; blank && i < n; i += 1024)   // blocks, so that a used bitmap is seen at once
	{
		uint32_t any = 0;
		for (size_t j = i, e = i + 1024 < n ? i + 1024 : n; j < e; j++) any |= buf[j];
		if (any != 0) blank = 0;
	}
	if (!blank) { raster_shape(buf, W, H, transparent, vert_offset, vert_count, wa, wb, wc, wd, wtx, wty, node_alpha); return; }
	ArtKey k;
	memset(&k, 0, sizeof(k));
	const double w[7] = { wa, wb, wc, wd, wtx, wty, node_alpha };
	memcpy(k.w, w, sizeof(w));
	k.off = vert_offset; k.count = vert_count; k.W = W; k.H = H; k.aa = g_cpu_aa; k.cut = g_cpu_radial_cut; k.avm1 = g_cpu_avm1;
	for (int i = 0; i < 128; i++)
		if (g_art[i].px != NULL && memcmp(&g_art[i].k, &k, sizeof(k)) == 0)
		{
			memcpy(buf, g_art[i].px, bytes);
			g_art[i].used = ++g_art_clock;
			return;
		}
	raster_shape(buf, W, H, transparent, vert_offset, vert_count, wa, wb, wc, wd, wtx, wty, node_alpha);
	for (;;)
	{
		int slot = -1, old = -1;
		for (int i = 0; i < 128; i++)
			if (g_art[i].px == NULL) slot = i;
			else if (old < 0 || g_art[i].used < g_art[old].used) old = i;
		if (slot >= 0 && g_art_bytes + bytes <= ART_MAX)
		{
			if ((g_art[slot].px = (uint32_t*) malloc(bytes)) == NULL) return;
			memcpy(g_art[slot].px, buf, bytes);
			g_art[slot].k = k; g_art[slot].used = ++g_art_clock;
			g_art_bytes += bytes;
			return;
		}
		if (old < 0) return;
		free(g_art[old].px);
		g_art[old].px = NULL;
		g_art_bytes -= (size_t) g_art[old].k.W * (size_t) g_art[old].k.H * sizeof(uint32_t);
	}
}

static void raster_shape(uint32_t* buf, int W, int H, int transparent,
                           uint32_t vert_offset, uint32_t vert_count,
                           double wa, double wb, double wc, double wd,
                           double wtx, double wty, double node_alpha)
{
	(void) transparent;  // blending uses true source alpha; see header note.
	if (buf == NULL || W <= 0 || H <= 0 || vert_count < 3) return;
	if (node_alpha <= 0.0) return;
""", 1),
 ("memset(g_high.own, 0, stride", "memset(own, 0, stride", 1),
 ("					uint16_t* o = g_high.own + stride", "					uint16_t* o = own + stride", 1),
 ("			const uint16_t* o = g_high.own + stride", "			const uint16_t* o = own + stride", 1),
 ("for (int i = 0; i < n; i++) g_high.it[i].run_x1 = INT_MIN;", "for (int i = 0; i < n; i++) it[i].run_x1 = INT_MIN;", 1),
 ("cpu_high_shade(&g_high.it[who - 1]", "cpu_high_shade(&it[who - 1]", 1),
 # only the painted part of each row is visited; a pixel that one path fills whole needs no averaging
 ("""		memset(own, 0, stride * 4 * (size_t) rows * sizeof(uint16_t));
""", """		memset(own, 0, stride * 4 * (size_t) rows * sizeof(uint16_t));
		int from[HIGH_BAND], to[HIGH_BAND];
		for (int y = 0; y < rows; y++) { from[y] = x1; to[y] = x0; }
""", 1),
 ("""				for (int y = a; y < b; y++)
				{
					uint16_t* o = own""", """				for (int y = a; y < b; y++)
				{
					const int row = (y >> 2) - band;
					if (r[0] >> 2 < from[row]) from[row] = r[0] >> 2;
					if ((r[2] + 3) >> 2 > to[row]) to[row] = (r[2] + 3) >> 2;
					uint16_t* o = own""", 1),
 ("""			const uint16_t* o = own + stride * 4 * (size_t) y;
""", """			const uint16_t* o = own + stride * 4 * (size_t) y + 4 * (size_t) (from[y] - x0);
			if (from[y] >= to[y]) continue;
""", 1),
 ("""			for (int x = x0; x < x1; x++, o += 4)
			{
				uint32_t sum[4]""", """			for (int x = from[y]; x < to[y]; x++, o += 4)
			{
				uint64_t q[4];
				for (int s = 0; s < 4; s++) memcpy(&q[s], o + stride * (size_t) s, sizeof(uint64_t));
				if ((q[0] | q[1] | q[2] | q[3]) == 0) continue;
				if (q[0] == q[1] && q[0] == q[2] && q[0] == q[3] && q[0] == (q[0] & 0xFFFF) * 0x0001000100010001ull)
				{
					const uint32_t c = cpu_high_shade(&it[(q[0] & 0xFFFF) - 1], x, band + y, 0);
					if (c >> 24 == 255) row[x] = c;
					else if (c != 0) row[x] = cpu_paint_over(row[x], c);
					continue;
				}
				uint32_t sum[4]""", 1),
]
