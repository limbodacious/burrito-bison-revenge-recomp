"""The scrambled squares: for a frame or two the whole window shows small garbage blocks over a finished
picture, which looks like the driver showing an image it has not finished (the cause is not proven).
A safeguard: a heavy frame is waited for before it is shown. A light frame is not touched.
Runs on render_webgpu.c after patch_spread.apply (it reads that patch's counters).

BBR_SCRAMBLE=0 turns it off. It is not BBR_WAIT=1, which waits for every frame."""

# Half of what patch_spread cuts at. Not measured: they only say which frames are waited for.
KB, VERTS = 1024, 131072

STEPS = [
    ("static void bbr_spread_frame(void);\n",
     "static void bbr_spread_frame(void);\n"
     "static void bbr_scramble_wait(WebGPURenderContext* ctx);     // at the end of this file\n"),
    ("\tif (!g_win_no_present) wgpuSurfacePresent(ctx->surface);\n",
     "\tif (!g_win_no_present) bbr_scramble_wait(ctx);\n"
     "\tif (!g_win_no_present) wgpuSurfacePresent(ctx->surface);\n"),
]

END = """
// --- The scrambled squares (tools/patch_scramble.py) ---
static void bbr_scramble_wait(WebGPURenderContext* ctx)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_SCRAMBLE"); on = e == NULL || atoi(e) != 0; }
	// the counters still hold this frame: the next one's start clears them
	if (on && (bbr_spread_cuts != 0 || ((bbr_spread_all_up + bbr_spread_up) >> 10) >= BBR_KB
	           || bbr_spread_all_drawn + bbr_spread_drawn >= BBR_VERTS))
		wgpuDevicePoll(ctx->device, 1, NULL);
}
""".replace("BBR_KB", f"{KB}ull").replace("BBR_VERTS", f"{VERTS}ull")


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text + END
