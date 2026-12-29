"""A heavy frame (a new background, a screen transition, the arena) goes to the graphics card in several
submits instead of one: the same commands in the same order, cut between two shapes of the stage's pass,
which is ended and then loaded again. Only the stage's own pass is cut, never a layer, mask or filter.
A light frame is not touched. Runs on render_webgpu.c right after patch_heavy.apply.

BBR_SPREAD=0 turns it off. BBR_SPREAD_KB and BBR_SPREAD_VERTS set how much one submit takes before the
next shape starts another one. BBR_SPREAD_LOG=1 prints each frame that was cut, =2 every frame."""

# Not measured, and nothing is sized from them: they only say where to cut. 2 MB is 131072 vertices, an
# eighth of the home part of the vertex buffer (HQS_HOME) and a sixteenth of its start size (DYN_VTX_START).
KB, VERTS = 2048, 262144

STEPS = [
    # what has gone up since the last submit
    ("static void up_write(WGPUQueue queue, WGPUBuffer buf, uint64_t offset, const void* data, size_t n)\n{\n",
     """static uint64_t bbr_spread_up = 0, bbr_spread_drawn = 0;   // since the last submit: bytes, vertices
static int bbr_spread_enabled;
static uint64_t bbr_spread_work = 0;                          // and pixels x slots of the bands
static void bbr_spread(WebGPURenderContext* ctx);              // at the end of this file
static void bbr_spread_frame(void);

static void up_write(WGPUQueue queue, WGPUBuffer buf, uint64_t offset, const void* data, size_t n)
{
"""),
    ("\tmemcpy(u->now + at, data, n);\n\tup_mark(u, at, n);\n",
     "\tmemcpy(u->now + at, data, n);\n\tup_mark(u, at, n);\n\tbbr_spread_up += n;\n"),
    # what has been drawn
    ("\tmark_note_draw(g_rp.pipe);\n",
     "\tmark_note_draw(g_rp.pipe);\n\tbbr_spread_drawn += (uint64_t) n * instances;\n"),
    # the scissor goes on in the new pass
    ("\tu32 first, n, instance;                 // the draw not sent yet, n = 0: none\n} g_rp;\n",
     "\tu32 first, n, instance;                 // the draw not sent yet, n = 0: none\n"
     "\tu32 sc[4]; int sc_on;                   // the scissor, for bbr_spread\n} g_rp;\n"),
    ("static void rp_scissor(WGPURenderPassEncoder p, u32 x, u32 y, u32 w, u32 h)\n{\n\trp_on(p);\n",
     "static void rp_scissor(WGPURenderPassEncoder p, u32 x, u32 y, u32 w, u32 h)\n{\n\trp_on(p);\n"
     "\tg_rp.sc[0] = x; g_rp.sc[1] = y; g_rp.sc[2] = w; g_rp.sc[3] = h; g_rp.sc_on = 1;\n"),
    ("static void rp_scissor_own(WGPURenderPassEncoder p, u32 x, u32 y, u32 w, u32 h)\n{\n\trp_on(p);\n",
     "static void rp_scissor_own(WGPURenderPassEncoder p, u32 x, u32 y, u32 w, u32 h)\n{\n\trp_on(p);\n"
     "\tg_rp.sc[0] = x; g_rp.sc[1] = y; g_rp.sc[2] = w; g_rp.sc[3] = h; g_rp.sc_on = 1;\n"),
    # a new frame starts from nothing
    ("\thqs_clock++;\n\thqs_new[0] = hqs_new[1]; hqs_new[1] = 0;\n",
     "\thqs_clock++;\n\thqs_new[0] = hqs_new[1]; hqs_new[1] = 0;\n\tbbr_spread_frame();\n"),
    # cut before a shape: the two places the stage's shapes are drawn from
    ("static void hqs_draw(WebGPURenderContext* ctx, const u32* v, size_t n, const u32* r, size_t rn, "
     "const u32* rec, size_t sn, const uint64_t id[2], u32 transform_id, u32 cxform_id)\n{\n",
     "static void hqs_draw(WebGPURenderContext* ctx, const u32* v, size_t n, const u32* r, size_t rn, "
     "const u32* rec, size_t sn, const uint64_t id[2], u32 transform_id, u32 cxform_id)\n{\n\tbbr_spread(ctx);\n"
     "\tfor (size_t i = 0; bbr_spread_enabled && rn && i + 6 <= n && bbr_spread_work < 64000000ull; i += 6)   // a band: its pixels x slots\n"
     "\t\tif ((v[4 * i + 2] & 0xA0000u) == 0xA0000u && v[4 * i + 3] < rn)\n"
     "\t\t{\n\t\t\tconst u32* h = r + 4 * (size_t) v[4 * i + 3];\n"
     "\t\t\tbbr_spread_work += (uint64_t) (h[2] & 0xFFFFu) * (h[2] >> 16) * (h[1] & 0xFFu);\n\t\t}\n"),
    ("\tif (!ctx->renderer_ok) return;\n#if EXACT_BLEND\n\tcnt_next();\n#endif\n",
     "\tif (!ctx->renderer_ok) return;\n\tbbr_spread(ctx);\n#if EXACT_BLEND\n\tcnt_next();\n#endif\n"),
]

END = """
// --- A heavy frame in several submits (tools/patch_spread.py) ---
static int bbr_spread_cuts = 0;
static uint64_t bbr_spread_all_up = 0, bbr_spread_all_drawn = 0;   // of the frame, before its last cut

static void bbr_spread_frame(void)   // reports the frame before this one
{
	static int log = -1;
	if (log < 0) { const char* e = getenv("BBR_SPREAD_LOG"); log = e ? atoi(e) : 0; }
	if (log > 1 || (log == 1 && bbr_spread_cuts != 0))
		fprintf(stderr, "spread: %d submits, %llu KB up, %llu vertices\\n", bbr_spread_cuts + 1,
		        (unsigned long long) ((bbr_spread_all_up + bbr_spread_up) >> 10),
		        (unsigned long long) (bbr_spread_all_drawn + bbr_spread_drawn));
	win_crash_load((bbr_spread_all_up + bbr_spread_up) >> 10, bbr_spread_all_drawn + bbr_spread_drawn);
	bbr_spread_cuts = 0;
	bbr_spread_all_up = bbr_spread_all_drawn = bbr_spread_up = bbr_spread_drawn = bbr_spread_work = 0;
}

static void bbr_spread(WebGPURenderContext* ctx)
{
	static int on = -1;
	static uint64_t max_up = BBR_KB << 10, max_drawn = BBR_VERTS;
	if (on < 0)
	{
		const char* e = getenv("BBR_SPREAD");
		bbr_spread_enabled = on = e == NULL || atoi(e) != 0;
		if ((e = getenv("BBR_SPREAD_KB")) != NULL && atoi(e) > 0) max_up = (uint64_t) atoi(e) << 10;
		if ((e = getenv("BBR_SPREAD_VERTS")) != NULL && atoi(e) > 0) max_drawn = (uint64_t) atoi(e);
	}
	if (!on || (bbr_spread_up < max_up && bbr_spread_drawn < max_drawn && bbr_spread_work < 64000000ull)) return;
	// only the stage's own pass, between two draws of it
	if (ctx->render_pass == NULL || ctx->offscreen_depth != 0 || ctx->child_layer_open != 0
	    || ctx->mask_capture_depth != 0 || g_nested_filter_level >= 0 || turned_layer_open() || g_side.parked) return;
#if HQM
	if (hqm_collecting) return;
#endif
#if SCN
	if (scn_busy) return;
	scn_busy = 1;   // what the scene still has to paint stays for the new pass
#endif
	rp_on(ctx->render_pass);
	rp_send();
	const __typeof__(g_rp) keep = g_rp;
	pass_stop(ctx);
	up_flush(ctx->queue);
	WGPUCommandBuffer sent[2]; size_t sent_n = 0;
	if (g_side.enc != NULL)   // layers first, as at the end of a frame
	{
		sent[sent_n++] = wgpuCommandEncoderFinish(g_side.enc, NULL);
		wgpuCommandEncoderRelease(g_side.enc);
		g_side.enc = NULL;
	}
	sent[sent_n++] = wgpuCommandEncoderFinish(ctx->encoder, NULL);
	wgpuCommandEncoderRelease(ctx->encoder);
	wgpuQueueSubmit(ctx->queue, sent_n, sent);
	for (size_t i = 0; i < sent_n; i++) wgpuCommandBufferRelease(sent[i]);
	ctx->encoder = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);

	WGPURenderPassColorAttachment color_att = {0};
	color_att.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
#if PHYS_SAMPLES == 1
	color_att.view = ctx->surface_view;
#else
	color_att.view = ctx->msaa_view;
	color_att.resolveTarget = ctx->surface_view;
#endif
	color_att.loadOp = WGPULoadOp_Load;
	color_att.storeOp = WGPUStoreOp_Store;
	WGPURenderPassDepthStencilAttachment ds_att = {0};
	ds_att.view = ctx->depth_stencil_view;
	ds_att.stencilLoadOp = WGPULoadOp_Load;
	ds_att.stencilStoreOp = WGPUStoreOp_Store;
	WGPURenderPassDescriptor rp_desc = {0};
	rp_desc.label = WGPU_LABEL("spread_pass");
	rp_desc.colorAttachmentCount = 1;
	rp_desc.colorAttachments = &color_att;
	rp_desc.depthStencilAttachment = &ds_att;
	ctx->render_pass = wgpuCommandEncoderBeginRenderPass(ctx->encoder, &rp_desc);

	// the state that was wanted is wanted still; the new pass has none of it
	g_rp = keep;
	g_rp.pass = ctx->render_pass;
	g_rp.pipe_set = NULL;
	g_rp.ref_set = 0;
	g_rp.vb_set = NULL;
	g_rp.n = 0;
	memset(g_rp.group_set, 0, sizeof(g_rp.group_set));
	if (keep.sc_on) rp_scissor_own(ctx->render_pass, keep.sc[0], keep.sc[1], keep.sc[2], keep.sc[3]);
#if SCN
	scn_busy = 0;
#endif
	bbr_spread_cuts++;
	bbr_spread_all_up += bbr_spread_up;
	bbr_spread_all_drawn += bbr_spread_drawn;
	bbr_spread_up = bbr_spread_drawn = bbr_spread_work = 0;
}
""".replace("BBR_KB", f"{KB}ull").replace("BBR_VERTS", f"{VERTS}ull")


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text + END
