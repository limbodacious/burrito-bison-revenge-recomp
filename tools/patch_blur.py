"""BBR_BLUR: cheaper glows, blurs, layers and blends (0 = as before). The picture is the same to the last bit.

1. A glow that crosses the edge of the picture is painted in a larger layer and its window is copied to the stage-sized
   one. What that one still holds was known for the layer painted last only, so with two such glows in a frame each copied
   the whole stage. Now it is known for every layer (g_kept_rect has a place for each): only the part in use is copied.
2. An outer glow or shadow under its object (every glow of the game that is placed on a timeline) is drawn with a program
   of its own: compose_main without the read of the source, whose value it does not use, and without the other kinds."""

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
]


def apply(t):
    for old, new in STEPS:
        assert t.count(old) == 1, f"patch_blur: {t.count(old)} of {old[:70]!r}"
        t = t.replace(old, new)
    return t
