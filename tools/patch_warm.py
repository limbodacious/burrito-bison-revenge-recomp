"""Make every graphics pipeline at start, so that no first use freezes the game. The runtime makes many of
them when a filter, blend mode, mask or turned picture first needs one. Both halves run on a second thread
behind a progress bar (winport/win_platform.c win_loading). Runs after patch_draw.apply."""

STEPS = [
    ("static void create_pipelines(WebGPURenderContext* ctx);\n",
     """static void create_pipelines(WebGPURenderContext* ctx);
extern void win_loading(const WGPUSurfaceConfiguration*, WGPUSurface, WGPUQueue, void (*)(void*), void*);
static void bbr_make_first(void* ctx) { create_pipelines(ctx); }
static void bbr_make_late(void* ctx);   // those the runtime would make on first use
"""),
    ("\tcreate_pipelines(ctx);\n",
     "\twin_loading(&g_win_surf, ctx->surface, ctx->queue, bbr_make_first, ctx);\n"),
    # they need renderer_ok
    ('\t\tfprintf(stderr, "Warning: WebGPU renderer not fully initialized, rendering disabled\\n");\n}\n',
     '\t\tfprintf(stderr, "Warning: WebGPU renderer not fully initialized, rendering disabled\\n");\n'
     "\tif (ctx->renderer_ok) win_loading(&g_win_surf, ctx->surface, ctx->queue, bbr_make_late, ctx);\n}\n"),
    # the bar counts them, and one made later is reported
    ("static void create_pipelines(WebGPURenderContext* ctx)\n{\n",
     """extern void win_load_step(void);
#define wgpuDeviceCreateRenderPipeline(d, p) (win_load_step(), wgpuDeviceCreateRenderPipeline(d, p))
#define wgpuDeviceCreateComputePipeline(d, p) (win_load_step(), wgpuDeviceCreateComputePipeline(d, p))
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
    return text
