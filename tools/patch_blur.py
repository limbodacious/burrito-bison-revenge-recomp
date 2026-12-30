"""BBR_BLUR: cheaper glows, blurs, layers and blends (0 = as before). The picture is the same to the last bit.

1. A glow that crosses the edge of the picture is painted in a larger layer and its window is copied to the stage-sized
   one. What that one still holds was known for the layer painted last only, so with two such glows in a frame each copied
   the whole stage. Now it is known for every layer (g_kept_rect has a place for each): only the part in use is copied.
2. An outer glow or shadow under its object (every glow of the game that is placed on a timeline) is drawn with a program
   of its own: compose_main without the read of the source, whose value it does not use, and without the other kinds.

With switches of their own (0 = as before):
BBR_WIPE   a mask that is done is not wiped off the stencil with a draw over the whole target. Each mask that is not inside
           another one gets the next number instead (g_msk.top + 1), so what older ones left behind has a lower number and
           counts as nothing. The clear at the start of the pass takes it all away. A mask in a mask is still one higher,
           and is wiped only if its outer one goes on. After MSK_MAX numbers in one target: as before.
           Composites test the stencil without a mask too, with 0: they ask "at least" now, which is the same as "equal"
           under a mask (nothing is above the open one) and always true without.
BBR_JOIN   a layer's pass that goes on in the target of the pass before it, with nothing in between, stays open; one that
           loads, draws nothing and stores is left out. Not together with BBR_HIDDEN=1. BBR_JOIN_LOG=1 counts them.
BBR_NOSTEP OpenGL goes without the compute step before each stencil pass (patch_freeze.py: a try against freezes).
           BBR_NOSTEP=0 brings it back. Vulkan and DX12 keep it."""

WIPE = r"""
// --- Masks without wipes (tools/patch_blur.py, BBR_WIPE) ---
#define MSK_MAX 200u      // the last number for a mask that stays; above it is room for masks in masks
static struct { u32 base, top; } g_msk, g_msk_save[8], g_msk_turned;   // level n is base + n; nothing left behind is above top
static WGPURenderPipeline g_msk_first;                                 // writes the number, whatever is there
static int msk_on(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_WIPE"); on = !(e != NULL && atoi(e) == 0); }
	return on;
}
static WGPUCompareFunction msk_compare(void) { return msk_on() ? WGPUCompareFunction_LessEqual : WGPUCompareFunction_Equal; }
static u32 msk_ref(u32 level)
{
	const u32 r = level == 0 ? 0 : g_msk.base + level;
	return r < 255u ? r : 255u;
}
static void msk_write(WebGPURenderContext* ctx)
{
	const int first = msk_on() && ctx->mask_ref == 1;
	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, first ? g_msk_first : ctx->stencil_write_pipeline);
	wgpuRenderPassEncoderSetStencilReference(ctx->render_pass, msk_ref(first ? 1 : ctx->mask_ref > 0 ? ctx->mask_ref - 1 : 0));
}
// All open masks of this target end: 1 = what they left can stay.
static int msk_drop(WebGPURenderContext* ctx)
{
	if (!msk_on() || ctx->mask_ref == 0 || g_msk.base + ctx->mask_ref > MSK_MAX) return 0;
	g_msk.top = g_msk.base + ctx->mask_ref;
	ctx->mask_ref = 0;
	return 1;
}

"""

JOIN = r"""
// --- Passes that go on where the last one stopped (tools/patch_blur.py, BBR_JOIN) ---
static int join_size(WGPUTextureView v, u32* w, u32* h);
static u32 join_n[3];     // passes, joined, left out
static int join_on(void)
{
	static int on = -1;
	if (on < 0)
	{
		const char* e = getenv("BBR_JOIN"); const char* hid = getenv("BBR_HIDDEN");
		on = !(e != NULL && atoi(e) == 0) && !(hid != NULL && atoi(hid) != 0);
	}
	return on;
}
// Loads and stores all it has: 1 = without a draw it does nothing.
static int join_keeps(const TapePass* s, int load, int store)
{
	if (s->d.timestampWrites != NULL || s->d.occlusionQuerySet != NULL || s->d.nextInChain != NULL) return 0;
	for (size_t i = 0; i < s->d.colorAttachmentCount; i++)
	{
		const WGPURenderPassColorAttachment* c = &s->c[i];
		if (c->view == NULL || c->resolveTarget != NULL || (load && c->loadOp != WGPULoadOp_Load) || (store && c->storeOp != WGPUStoreOp_Store)) return 0;
	}
	if (s->d.depthStencilAttachment == NULL) return 1;
	const WGPURenderPassDepthStencilAttachment* z = &s->z;
	return (int) z->depthLoadOp == 0 && (int) z->depthStoreOp == 0 && !z->depthReadOnly && !z->stencilReadOnly
	       && (!load || z->stencilLoadOp == WGPULoadOp_Load) && (!store || z->stencilStoreOp == WGPUStoreOp_Store);
}
static int join_empty(const TapePass* s, u32 k, u32 to)
{
	if (!join_keeps(s, 1, 1)) return 0;
	for (k++; k < to; k++)
	{
		if (g_tape.op[k].op == TAPE_DRAW) return 0;
		if (g_tape.op[k].op == TAPE_END) return 1;
	}
	return 0;
}
// Goes on in p, which was begun as `a`, as if `b` had begun. 0 = not possible. cut: p has a scissor or viewport.
static int join_goes_on(WGPURenderPassEncoder p, const TapePass* a, const TapePass* b, int cut)
{
	const int z = a->d.depthStencilAttachment != NULL;
	if (a->d.colorAttachmentCount != b->d.colorAttachmentCount || z != (b->d.depthStencilAttachment != NULL)
	    || !join_keeps(a, 0, 1) || !join_keeps(b, 1, 0) || (z && a->z.view != b->z.view)) return 0;
	for (size_t i = 0; i < a->d.colorAttachmentCount; i++)
		if (a->c[i].view != b->c[i].view || a->c[i].depthSlice != b->c[i].depthSlice) return 0;
	if (cut)
	{
		u32 w, h;
		if (!z || !join_size(a->z.view, &w, &h)) return 0;   // the stencil has the target's size, and no smaller copies
		wgpuRenderPassEncoderSetScissorRect(p, 0, 0, w, h);
		wgpuRenderPassEncoderSetViewport(p, 0.0f, 0.0f, (float) w, (float) h, 0.0f, 1.0f);
	}
	if (z) wgpuRenderPassEncoderSetStencilReference(p, 0);
	return 1;
}
static void join_end(WGPURenderPassEncoder* p)
{
	if (*p == NULL) return;
	wgpuRenderPassEncoderEnd(*p); wgpuRenderPassEncoderRelease(*p);
	*p = NULL;
}
static void join_log(void)
{
	static int log = -1; static u32 frames = 0;
	if (log < 0) { const char* e = getenv("BBR_JOIN_LOG"); log = e != NULL && atoi(e) != 0; }
	if (!log || ++frames % 90 != 0) return;
	fprintf(stderr, "layers: %u passes, %u of them joined to the one before, %u empty ones left out\n", join_n[0], join_n[1], join_n[2]);
	join_n[0] = join_n[1] = join_n[2] = 0;
}

"""

STEPS = [
    # 1. a rect for each layer texture
    ("static struct { WGPUTexture tex; WGPUTextureView view; u32 x0, y0, x1, y1; } g_kept_rect[2];\n",
     """#define KEPT_MAX (2 * SIDE_MAX + 2)
static struct { WGPUTexture tex; WGPUTextureView view; u32 x0, y0, x1, y1; } g_kept_rect[KEPT_MAX];
static int g_kept_n = 2;     // places in use so far
static int bbr_blur_on(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_BLUR"); on = !(e != NULL && atoi(e) == 0); }
	return on;
}
// The place of `to`, or a free one. 0 and 1 are also what the layer (0) or its source (1) falls back to.
static int kept_place(int which, WGPUTexture to)
{
	if (!bbr_blur_on()) return which;
	for (int i = 0; i < g_kept_n; i++) if (g_kept_rect[i].tex == to) return i;
	for (int i = 2; i < g_kept_n; i++) if (g_kept_rect[i].tex == NULL) return i;
	return g_kept_n < KEPT_MAX ? g_kept_n++ : which;
}
"""),
    ("""		for (int i = 0; i < 2; i++)
			if (g_kept_rect[i].tex != NULL && (d->colorAttachments[k].view == g_kept_rect[i].view
""", """		for (int i = 0; i < g_kept_n; i++)
			if (g_kept_rect[i].tex != NULL && (d->colorAttachments[k].view == g_kept_rect[i].view
"""),
    ("""	for (int i = 0; i < 2; i++)
		if (g_kept_rect[i].tex == to->texture) g_kept_rect[i].tex = NULL;
""", """	for (int i = 0; i < g_kept_n; i++)
		if (g_kept_rect[i].tex == to->texture) g_kept_rect[i].tex = NULL;
"""),
    ("""	u32 cx0 = x0, cy0 = y0, cx1 = x1, cy1 = y1;
	if (g_kept_rect[which].tex != to || g_kept_rect[which].view != to_view)
""", """	u32 cx0 = x0, cy0 = y0, cx1 = x1, cy1 = y1;
	which = kept_place(which, to);
	if (g_kept_rect[which].tex != to || g_kept_rect[which].view != to_view)
"""),
    # 2. the outer glow's own program
    ("""	"@fragment fn fs_main(@location(0) uv: vec2f) -> @location(0) vec4f { return " HQM_CUT("compose_main(uv)") "; }\\n"
""", """	// compose_main for kind 0, variant 0, no knockout, no source in it (BBR_BLUR).
	"fn compose_outer(uv: vec2f) -> vec4f {\\n"
	"  let dims = vec2f(textureDimensions(blur_tex));\\n"
	"  let p = vec2i(floor(uv * dims));\\n"
	"  let off = round(params.blur_off.xy * dims * 256.0) / 256.0;\\n"
	"  let level = blur_level(p, off, 0.0);\\n"
	"  let cc = vec4u(round(clamp(params.color1, vec4f(0.0), vec4f(1.0)) * 255.0));\\n"
	"  let amount = u32(floor(min(level * params.misc.x + 0.0001, 255.0)));\\n"
	"  let o = mul8(mul8(vec4u(cc.rgb, 255u), cc.a), amount);\\n"
	"  return vec4f(min(o, vec4u(255u))) / 255.0;\\n"
	"}\\n"
	"@fragment fn fs_outer(@location(0) uv: vec2f) -> @location(0) vec4f { return " HQM_CUT("compose_outer(uv)") "; }\\n"
	"@fragment fn fs_main(@location(0) uv: vec2f) -> @location(0) vec4f { return " HQM_CUT("compose_main(uv)") "; }\\n"
"""),
    ("static const char* compose_wgsl =\n",
     "static WGPURenderPipeline g_compose_outer;   // BBR_BLUR: an outer glow or shadow whose object is drawn by itself\n"
     "static const char* compose_wgsl =\n"),
    ("""		ctx->compose_atop_pipeline = BBR_TIMED(&rpd, wgpuDeviceCreateRenderPipeline(ctx->device, &rpd));
""", """		ctx->compose_atop_pipeline = BBR_TIMED(&rpd, wgpuDeviceCreateRenderPipeline(ctx->device, &rpd));
		if (bbr_blur_on())
		{
			fs.entryPoint = WGPU_LABEL("fs_outer");
			g_compose_outer = BBR_TIMED(&rpd, wgpuDeviceCreateRenderPipeline(ctx->device, &rpd));
		}
"""),
    ("""		variant == 1 && !knockout && composite_source ? ctx->compose_atop_pipeline : ctx->compose_pipeline);
""", """		variant == 1 && !knockout && composite_source ? ctx->compose_atop_pipeline
		: kind == 0 && variant == 0 && !knockout && !composite_source && g_compose_outer != NULL ? g_compose_outer
		: ctx->compose_pipeline);
"""),
    ("	if (ctx->compose_pipeline) wgpuRenderPipelineRelease(ctx->compose_pipeline);\n",
     "	if (ctx->compose_pipeline) wgpuRenderPipelineRelease(ctx->compose_pipeline);\n"
     "	if (g_compose_outer) wgpuRenderPipelineRelease(g_compose_outer);\n	g_compose_outer = NULL;\n"),

    # BBR_WIPE
    ("static const char* stencil_clear_wgsl =\n", WIPE + "static const char* stencil_clear_wgsl =\n"),
    ("	    || pipe == c->stencil_write_pipeline || pipe == c->stencil_clear_pipeline) return;\n",
     "	    || pipe == c->stencil_write_pipeline || pipe == c->stencil_clear_pipeline || pipe == g_msk_first) return;\n"),
    ("	assert(ctx->stencil_write_pipeline != NULL);\n", """	assert(ctx->stencil_write_pipeline != NULL);
	if (msk_on())
	{
		WGPUDepthStencilState ds_first = ds_write;
		ds_first.stencilFront.compare = WGPUCompareFunction_Always;
		ds_first.stencilFront.passOp = WGPUStencilOperation_Replace;
		ds_first.stencilBack = ds_first.stencilFront;
		rp_desc.label = WGPU_LABEL("stencil_first_pipeline");
		rp_desc.depthStencil = &ds_first;
		g_msk_first = BBR_TIMED(&rp_desc, wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc));
		assert(g_msk_first != NULL);
		rp_desc.depthStencil = &ds_write;
	}
"""),
    ("	if (ctx->stencil_write_pipeline)\n		wgpuRenderPipelineRelease(",
     "	if (g_msk_first) wgpuRenderPipelineRelease(g_msk_first);\n	g_msk_first = NULL;\n"
     "	if (ctx->stencil_write_pipeline)\n		wgpuRenderPipelineRelease("),
    ("	ctx->mask_save_sp = 0;\n", "	ctx->mask_save_sp = 0;\n	g_msk.base = g_msk.top = 0;   // the stencil is cleared\n"),
    ("	if (ctx->mask_ref == 0) return;\n	if (ctx->render_pass != NULL)\n",
     "	if (ctx->mask_ref == 0 || (ctx->mask_ref == 1 && msk_drop(ctx))) return;\n	if (ctx->render_pass != NULL)\n"),
    ("	while (ctx->mask_ref > ref)\n		pop_mask_level(ctx);\n",
     "	if (ref == 0) msk_drop(ctx);\n	while (ctx->mask_ref > ref)\n		pop_mask_level(ctx);\n"),
    ("	if (ctx->mask_ref < 255u) ctx->mask_ref++;\n",
     "	if (ctx->mask_ref == 0) g_msk.base = g_msk.top;\n	if (ctx->mask_ref < 255u) ctx->mask_ref++;\n"),
    ("	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, ctx->stencil_write_pipeline);\n"
     "	wgpuRenderPassEncoderSetStencilReference(ctx->render_pass, ctx->mask_ref - 1);\n", "	msk_write(ctx);\n"),
    # a layer has a stencil of its own, cleared when it begins
    ("		ctx->mask_save_cap[ctx->mask_save_sp] = ctx->mask_capture_depth;\n",
     "		ctx->mask_save_cap[ctx->mask_save_sp] = ctx->mask_capture_depth;\n"
     "		g_msk_save[ctx->mask_save_sp] = g_msk;\n		g_msk.base = g_msk.top = 0;\n"),
    ("			ctx->mask_capture_depth = ctx->mask_save_cap[ctx->mask_save_sp];\n",
     "			ctx->mask_capture_depth = ctx->mask_save_cap[ctx->mask_save_sp];\n			g_msk = g_msk_save[ctx->mask_save_sp];\n"),
    ("	g_turned.mask_capture_depth = ctx->mask_capture_depth;\n",
     "	g_turned.mask_capture_depth = ctx->mask_capture_depth;\n	g_msk_turned = g_msk;\n	g_msk.base = g_msk.top = 0;\n"),
    ("	ctx->mask_capture_depth = g_turned.mask_capture_depth;\n",
     "	ctx->mask_capture_depth = g_turned.mask_capture_depth;\n	g_msk = g_msk_turned;\n"),

    # BBR_JOIN
    ("// Plays [from, to) into e and lets go of what it held.", JOIN + "// Plays [from, to) into e and lets go of what it held."),
    ("	hid_open = NULL;\n	for (u32 k = from; k < to; k++)\n",
     "	hid_open = NULL;\n	WGPURenderPassEncoder held = NULL;   // a pass whose end is put off\n	u32 held_s = 0; int cut = 0;\n"
     "	const int join = e != NULL && join_on();\n	for (u32 k = from; k < to; k++)\n"),
    ("			if (e != NULL) { bbr_freeze_step(e, &s->d); win_recover_pass(s->d.label.data);",
     """			if (join)
			{
				join_n[0]++;
				if (join_empty(s, k, to)) join_n[2]++;
				else if (held != NULL && join_goes_on(held, &g_tape.pass[held_s], s, cut))
				{
					win_recover_pass(s->d.label.data);
					p = held; held = NULL; held_s = o->i; cut = 0; join_n[1]++;
				}
				else { join_end(&held); held_s = o->i; cut = 0; }
			}
			if (e != NULL && p == NULL && !(join && join_empty(s, k, to))) { bbr_freeze_step(e, &s->d); win_recover_pass(s->d.label.data);"""),
    ("		case TAPE_END: if (p != NULL) {", "		case TAPE_END: if (join) { if (p != NULL) held = p; p = NULL; } else if (p != NULL) {"),
    ("		case TAPE_SCISSOR: if (p != NULL)", "		case TAPE_SCISSOR: cut = 1; if (p != NULL)"),
    ("		case TAPE_PORT: if (p != NULL)", "		case TAPE_PORT: cut = 1; if (p != NULL)"),
    ("			const TapeCopy* c = &g_tape.copy[o->i];\n", "			join_end(&held);\n			const TapeCopy* c = &g_tape.copy[o->i];\n"),
    ("		}\n	}\n	hid_open = p;\n}\n", "		}\n	}\n	join_end(&held);\n	hid_open = p;\n}\n"),
    ("static uint64_t keep_age(WGPUTexture t)\n", """static int join_size(WGPUTextureView v, u32* w, u32* h)
{
	const u32 at = keep_find(&keep_view_at, v, 0), k = at != 0 ? keep_view[at].tex : 0;
	if (k == 0 || keep_view[at].id != keep_tex[k].id || keep_tex[k].w == 0 || keep_tex[k].h == 0) return 0;
	*w = keep_tex[k].w; *h = keep_tex[k].h;
	return 1;
}

static uint64_t keep_age(WGPUTexture t)
"""),
    ("	tape_clear();\n	g_keep.n = 0;\n", "	tape_clear();\n	join_log();\n	g_keep.n = 0;\n"),

    # BBR_NOSTEP
    ("on = v == NULL || atoi(v) != 0; }\n	if (!on || d->depthStencilAttachment == NULL",
     "on = v == NULL || atoi(v) != 0; }\n	static int gl_too = -1;\n"
     "	if (gl_too < 0) { const char* v = getenv(\"BBR_NOSTEP\"); gl_too = v != NULL && atoi(v) == 0; }\n"
     "	if (g_win_gl && !gl_too) return;\n	if (!on || d->depthStencilAttachment == NULL"),
]

# (how often, old, new)
MANY = [
    (2, "		wgpuRenderPassEncoderSetPipeline(ctx->render_pass,\n			ctx->stencil_write_pipeline);\n"
        "		wgpuRenderPassEncoderSetStencilReference(ctx->render_pass,\n			ctx->mask_ref > 0 ? ctx->mask_ref - 1 : 0);\n",
     "		msk_write(ctx);\n"),
    (11, "SetStencilReference(ctx->render_pass, ctx->mask_ref);", "SetStencilReference(ctx->render_pass, msk_ref(ctx->mask_ref));"),
    # composite, compose (and alpha mask), blend, blend shader, child layer, turned layer
    (6, "	ds.stencilFront.compare = WGPUCompareFunction_Equal;\n", "	ds.stencilFront.compare = msk_compare();\n"),
]


def apply(t):
    for old, new in STEPS:
        assert t.count(old) == 1, f"patch_blur: {t.count(old)} of {old[:70]!r}"
        t = t.replace(old, new)
    for n, old, new in MANY:
        assert t.count(old) == n, f"patch_blur: {t.count(old)}, not {n}, of {old[:70]!r}"
        t = t.replace(old, new)
    return t
