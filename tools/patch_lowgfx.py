"""low_graphics = 1 in settings.ini (winport/win_settings.c), for the driver reset on an Intel HD 520. NOT a proven fix.
It sets: SWF_HIGH_SCAN=0 (no edge smoothing), BBR_NOGLOW=1 (no glow, blur, shadow or bevel; colour changes stay),
BBR_SPREAD_VERTS=20000 (a frame goes to the chip in small pieces), BBR_SPREAD_WAIT=1 (each is waited for) and BBR_WAIT=1
(each frame too). On 2026-12-29 no single one of these stopped the reset; small pieces with waiting ran 5 of 5 clean
but slowly, at 16 to 28 fps with full drawing. Together with the lighter drawing they had not been run.
apply(rel, text) for avm2_display.c and render_webgpu.c, after every other patch."""
DISPLAY = [
    ("static void clear_filters(Avm2Context* ctx, Avm2DisplayObjectExt* ext)\n{\n",
     """static int bbr_keep_filter(int kind)   // BBR_NOGLOW=1: only colour changes (tools/patch_lowgfx.py)
{
	static int off = -1;
	if (off < 0) { const char* e = getenv("BBR_NOGLOW"); off = e != NULL && e[0] == '1'; }
	return !off || kind == AVM2_FILTER_COLOR_MATRIX;
}

static void clear_filters(Avm2Context* ctx, Avm2DisplayObjectExt* ext)
{
"""),
    ("""	for (uint32_t i = 0; i < count; i++)
		avm2_filter_copy(ctx, &ext->filters[i], &src[i]);
	ext->filter_count = count;
""", """	uint32_t kept = 0;
	for (uint32_t i = 0; i < count; i++)
		if (bbr_keep_filter(src[i].kind)) avm2_filter_copy(ctx, &ext->filters[kept++], &src[i]);
	ext->filter_count = kept;
"""),
    ("""	for (uint32_t i = 0; i < count; i++)
		avm2_filter_from_tag(&tags[i], &ext->filters[i]);
	ext->filter_count = count;
""", """	uint32_t kept = 0;
	for (uint32_t i = 0; i < count; i++)
		if (bbr_keep_filter(tags[i].kind)) avm2_filter_from_tag(&tags[i], &ext->filters[kept++]);
	ext->filter_count = kept;
""")]
RENDER = [("\twgpuQueueSubmit(ctx->queue, sent_n, sent);\n",
    "\twgpuQueueSubmit(ctx->queue, sent_n, sent);\n"
    "\tstatic int piece_wait = -1;\n"
    "\tif (piece_wait < 0) piece_wait = hand_env(\"BBR_SPREAD_WAIT\");\n"
    "\tif (piece_wait) wgpuDevicePoll(ctx->device, 1, NULL);   // tools/patch_lowgfx.py\n")]
def apply(rel, t):
    for old, new in {"avm2_display.c": DISPLAY, "render_webgpu.c": RENDER}.get(rel.split("/")[-1], []):
        assert t.count(old) == 1, f"patch_lowgfx: {t.count(old)} of {old[:60]!r}"
        t = t.replace(old, new)
    return t
