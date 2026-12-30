"""Make every graphics pipeline at start, so that no first use freezes the game. The runtime makes many of
them when a filter, blend mode, mask or turned picture first needs one. Both halves run on a second thread
behind a progress bar (winport/win_platform.c win_loading). Runs after patch_draw.apply.

OpenGL: the driver takes 6 to 7 s over each program made from the big fragment shader, and there were five.
Four of them are put off until something is drawn with them (BBR_PUT_OFF=0: made at the start as before). Three
belong to the blend modes ALPHA, ERASE, SUBTRACT, INVERT and HARDLIGHT: the movies place objects only with NORMAL,
LAYER and ADD, and no script sets blendMode. The fourth is for bitmaps with a colour above their alpha; whether
there are any is known when the bitmaps go up, and it is made then, before the first picture.
win_platform.c keeps the finished programs in shader-cache for the next start.
BBR_FPS prints what the start took and the five slowest pipelines."""

import re

STEPS = [
    ("static void create_pipelines(WebGPURenderContext* ctx);\n",
     """static void create_pipelines(WebGPURenderContext* ctx);
extern void win_loading(const WGPUSurfaceConfiguration*, WGPUSurface, WGPUQueue, void (*)(void*), void*);
static Uint64 bbr_start_at;
static void bbr_make_first(void* ctx) { bbr_start_at = SDL_GetTicksNS(); create_pipelines(ctx); }
static void bbr_make_late(void* ctx);   // those the runtime would make on first use
static int bbr_can_put_off(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_PUT_OFF"); on = e == NULL || atoi(e) != 0; }
	return on;
}
extern void win_load_report(void);
static WGPURenderPipeline bbr_need(WGPURenderPipeline* slot);   // makes one that was put off
"""),
    # win_platform.c: how long showing the picture takes, and on OpenGL which texture holds it
    ("#define wgpuSurfacePresent(...) (wgpuSurfacePresent(__VA_ARGS__), win_dred_check())\n",
     "extern void win_sent(void), win_present_start(void), win_present_end(void), win_gl_watch(int w, int h);\n"
     "#define wgpuSurfacePresent(...) (win_present_start(), wgpuSurfacePresent(__VA_ARGS__), win_present_end(), win_dred_check())\n"
     "#define wgpuQueueOnSubmittedWorkDone(...) (win_sent(), wgpuQueueOnSubmittedWorkDone(__VA_ARGS__))\n"),
    ("\t\tg_gl_frame = (wgpuDeviceCreateTexture)(ctx->device, &d);\n",
     "\t\twin_gl_watch((int) d.size.width, (int) d.size.height);\n"
     "\t\tg_gl_frame = (wgpuDeviceCreateTexture)(ctx->device, &d);\n\t\twin_gl_watch(0, 0);\n"),
    # those put off on OpenGL, and the places that draw with them
    ("\t\tg_alpha_mark_pipeline[1] = wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc);\n",
     "\t\tbbr_later(ctx->device, &g_alpha_mark_pipeline[1], &rp_desc);\n"),
    ("\t\tg_alpha_mark_pipeline[0] = wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc);\n",
     "\t\tbbr_later(ctx->device, &g_alpha_mark_pipeline[0], &rp_desc);\n"),
    ("\t\tg_cnt.count = wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc);\n",
     "\t\tbbr_later(ctx->device, &g_cnt.count, &rp_desc);\n"),
    ("\t\tWGPURenderPipeline pl = wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc);\n\t\tassert(pl != NULL);\n"
     "\t\tif (ae == 0) ctx->blend_alpha_pipeline = pl; else ctx->blend_erase_pipeline = pl;\n",
     "\t\tbbr_later(ctx->device, ae == 0 ? &ctx->blend_alpha_pipeline : &ctx->blend_erase_pipeline, &rp_desc);\n"),
    ("\t\t\tg_fill_premul.pipeline[k] = wgpuDeviceCreateRenderPipeline(ctx->device, &rp_desc);\n"
     "\t\t\tassert(g_fill_premul.pipeline[k] != NULL);\n",
     "\t\t\tbbr_later(ctx->device, &g_fill_premul.pipeline[k], &rp_desc);\n"),
    ("\tif (blend_mode == 11) g_mark_ctx = ctx;\n",
     "\tif (blend_mode == 11) { g_mark_ctx = ctx; bbr_need(&g_alpha_mark_pipeline[0]); bbr_need(&g_alpha_mark_pipeline[1]); }\n"),
    ("|| g_cnt.count == NULL || g_cnt.flag == NULL) return;\n",
     "|| bbr_need(&g_cnt.count) == NULL || g_cnt.flag == NULL) return;\n"),
    ("\t\tcase 11: pipeline = ctx->blend_alpha_pipeline; break;\n\t\tcase 12: pipeline = ctx->blend_erase_pipeline; break;\n",
     "\t\tcase 11: pipeline = bbr_need(&ctx->blend_alpha_pipeline); break;\n\t\tcase 12: pipeline = bbr_need(&ctx->blend_erase_pipeline); break;\n"),
    ("\tfree(pool_of);\n",
     "\tfree(pool_of);\n#if FILL_PREMUL\n"
     "\tif (g_fill_premul.wanted) { bbr_need(&g_fill_premul.pipeline[0]); bbr_need(&g_fill_premul.pipeline[1]); }\n#endif\n"),
    ("\t\t\twgpuRenderPassEncoderSetPipeline(ctx->render_pass, g_fill_premul.pipeline[ctx->mask_ref != 0]);\n",
     "\t\t\twgpuRenderPassEncoderSetPipeline(ctx->render_pass, bbr_need(&g_fill_premul.pipeline[ctx->mask_ref != 0]));\n"),
    ("\tcreate_pipelines(ctx);\n",
     "\twin_loading(&g_win_surf, ctx->surface, ctx->queue, bbr_make_first, ctx);\n"),
    # they need renderer_ok
    ('\t\tfprintf(stderr, "Warning: WebGPU renderer not fully initialized, rendering disabled\\n");\n}\n',
     '\t\tfprintf(stderr, "Warning: WebGPU renderer not fully initialized, rendering disabled\\n");\n'
     "\tif (ctx->renderer_ok) win_loading(&g_win_surf, ctx->surface, ctx->queue, bbr_make_late, ctx);\n}\n"),
    # the bar counts them, and one made later is reported
    ("static void create_pipelines(WebGPURenderContext* ctx)\n{\n",
     """extern void win_load_step(void);
static struct { char name[40]; double ms; } bbr_slow[5];
static double bbr_made_ms;
static int bbr_made, bbr_put_off;
static void bbr_timed(WGPUStringView label, Uint64 from)
{
	const double ms = (double) (SDL_GetTicksNS() - from) / 1e6;
	bbr_made++;
	bbr_made_ms += ms;
	int at = 5;
	while (at > 0 && ms > bbr_slow[at - 1].ms) at--;
	if (at == 5) return;
	memmove(&bbr_slow[at + 1], &bbr_slow[at], (size_t) (4 - at) * sizeof(bbr_slow[0]));
	const char* s = label.data != NULL ? label.data : "?";
	snprintf(bbr_slow[at].name, sizeof(bbr_slow[at].name), "%.*s", label.length == WGPU_STRLEN || label.data == NULL ? 39 : (int) label.length, s);
	bbr_slow[at].ms = ms;
}
// round every call below (see apply)
#define BBR_TIMED(p, make) ({ const Uint64 from_ = SDL_GetTicksNS(); __auto_type made_ = make; bbr_timed((p)->label, from_); made_; })
#define wgpuDeviceCreateRenderPipeline(d, p) (win_load_step(), wgpuDeviceCreateRenderPipeline(d, p))
#define wgpuDeviceCreateComputePipeline(d, p) (win_load_step(), wgpuDeviceCreateComputePipeline(d, p))

// A pipeline that is put off: its description with everything that points into create_pipelines copied.
typedef struct
{
	WGPURenderPipeline* slot;   // NULL: free, or made
	WGPUDevice device;
	WGPURenderPipelineDescriptor d;
	WGPUVertexBufferLayout vb;
	WGPUVertexAttribute attrs[2];
	WGPUFragmentState fs;
	WGPUColorTargetState target;
	WGPUBlendState blend;
	WGPUDepthStencilState ds;
} BbrLater;
static BbrLater bbr_laters[8];
static void bbr_later_free(BbrLater* l)
{
	wgpuShaderModuleRelease(l->d.vertex.module);
	wgpuShaderModuleRelease(l->fs.module);
	wgpuPipelineLayoutRelease(l->d.layout);
	l->slot = NULL;
}
static void bbr_later(WGPUDevice device, WGPURenderPipeline* slot, const WGPURenderPipelineDescriptor* d)
{
	BbrLater* l = NULL;
	for (int i = 0; i < 8; i++) if (bbr_laters[i].slot == slot) bbr_later_free(&bbr_laters[i]);   // of a device that was lost
	for (int i = 0; i < 8 && l == NULL; i++) if (bbr_laters[i].slot == NULL) l = &bbr_laters[i];
	if (!g_win_gl || !bbr_can_put_off() || l == NULL || d->vertex.bufferCount != 1 || d->vertex.buffers->attributeCount != 2
	    || d->fragment->targetCount != 1 || d->fragment->targets->blend == NULL || d->depthStencil == NULL)
	{
		*slot = BBR_TIMED(d, wgpuDeviceCreateRenderPipeline(device, d));
		assert(*slot != NULL);
		return;
	}
	l->slot = slot; l->device = device;
	l->d = *d;
	l->vb = *d->vertex.buffers;
	memcpy(l->attrs, l->vb.attributes, sizeof(l->attrs));
	l->fs = *d->fragment;
	l->target = *l->fs.targets;
	l->blend = *l->target.blend;
	l->ds = *d->depthStencil;
	l->vb.attributes = l->attrs; l->d.vertex.buffers = &l->vb;
	l->target.blend = &l->blend; l->fs.targets = &l->target; l->d.fragment = &l->fs;
	l->d.depthStencil = &l->ds;
	wgpuShaderModuleAddRef(l->d.vertex.module);
	wgpuShaderModuleAddRef(l->fs.module);
	wgpuPipelineLayoutAddRef(l->d.layout);
	bbr_put_off++;
	*slot = NULL;
}
static WGPURenderPipeline bbr_need(WGPURenderPipeline* slot)
{
	for (int i = 0; *slot == NULL && i < 8; i++)
	{
		BbrLater* l = &bbr_laters[i];
		if (l->slot != slot) continue;
		*slot = BBR_TIMED(&l->d, wgpuDeviceCreateRenderPipeline(l->device, &l->d));
		bbr_later_free(l);
	}
	return *slot;
}
static void create_pipelines(WebGPURenderContext* ctx)
{
"""),
    # after the last of the functions it calls
    ("static void turned_layer_release(TurnedLayer* l)\n{\n",
     """static void bbr_make_late(void* p)
{
	WebGPURenderContext* ctx = p;
	render_webgpu_ensure_filter_resources(ctx);
	render_webgpu_ensure_blend_resources(ctx);
	ensure_child_layer_resources(ctx, 0);   // its pipelines are shared by all levels
	ensure_displace_resources(ctx);
	ensure_color_matrix_resources(ctx);
	if (edge_scan_on()) turned_pipeline_ready(ctx);   // its layout has the mask's group
	win_load_report();
	if (getenv("BBR_FPS") == NULL) return;
	fprintf(stderr, "[start] %d pipelines in %.0f ms, %.0f ms with the rest; %d put off\\n",
		bbr_made, bbr_made_ms, (double) (SDL_GetTicksNS() - bbr_start_at) / 1e6, bbr_put_off);
	for (int i = 0; i < 5 && bbr_slow[i].ms > 0; i++) fprintf(stderr, "[start]   %6.0f ms %s\\n", bbr_slow[i].ms, bbr_slow[i].name);
}

static void turned_layer_release(TurnedLayer* l)
{
"""),
]


def apply(text):
    # win_platform.c hands the same DirectX 12 command signatures to every pipeline, which is only right
    # while nothing is drawn indirectly.
    assert "Indirect(" not in text, "patch_warm: an indirect draw appeared; remove reused_signature in win_platform.c"
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    # the macros keep their exact wording: patch_time.py builds on it
    head, tail = text.split("// A pipeline that is put off:")
    tail, n = re.subn(r"wgpuDeviceCreate(Render|Compute)Pipeline\(ctx->device, (&\w+)\)", r"BBR_TIMED(\2, \g<0>)", tail)
    assert n > 20, f"patch_warm: only {n} pipelines found to time"
    return head + "// A pipeline that is put off:" + tail
