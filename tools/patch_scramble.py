"""The scrambled squares: for a frame or two the whole window shows small garbage blocks over a finished
picture, which looks like the driver showing an image it has not finished (the cause is not proven).
A safeguard: a heavy frame is waited for before it is shown. A light frame is not touched.
Runs on render_webgpu.c after patch_spread.apply (it reads that patch's counters).

On OpenGL that wait is not needed: wgpu draws, copies to the window and swaps in one OpenGL context, and the driver
runs those in the order given, so an unfinished picture cannot be shown. There each frame waits for the one BEFORE it
instead: the chip draws one frame while the processor makes the next, and no more than two are ever queued.
Vulkan does the same since Dec 30: the old wait cost about 10 ms a picture (23 fps in the shop, 34 without it), and no
wait at all let the chip stall once in 24 s. DX12 keeps the old wait.

BBR_AHEAD=0     the old wait on OpenGL and Vulkan too.
BBR_SCRAMBLE=0  no wait of either kind. It is not BBR_WAIT=1, which waits for every frame."""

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
static volatile unsigned bbr_ahead_done;   // the newest frame the chip has finished
static void bbr_ahead_finished(WGPUQueueWorkDoneStatus status, WGPUStringView message, void* frame, void* unused)
{
	(void) status; (void) message; (void) unused;
	const unsigned f = (unsigned) (uintptr_t) frame;
	if ((int) (f - bbr_ahead_done) > 0) bbr_ahead_done = f;
}

// OpenGL: called between a frame's last submit and its present. Asks and sleeps, because a blocking
// wgpuDevicePoll ends the program when OpenGL takes over 2.1 s. Going on early is safe for the picture.
static void bbr_ahead_wait(WebGPURenderContext* ctx)
{
	static unsigned frame;
	WGPUQueueWorkDoneCallbackInfo done = {0};
	done.mode = WGPUCallbackMode_AllowSpontaneous;
	done.callback = bbr_ahead_finished; done.userdata1 = (void*) (uintptr_t) ++frame;
	wgpuQueueOnSubmittedWorkDone(ctx->queue, done);
	const double from = emscripten_get_now();
	while ((int) (bbr_ahead_done - (frame - 1)) < 0)
	{
		wgpuDevicePoll(ctx->device, 0, NULL);
		if ((int) (bbr_ahead_done - (frame - 1)) >= 0 || emscripten_get_now() - from > 2000) break;
		SDL_Delay(1);
	}
}

static void bbr_scramble_wait(WebGPURenderContext* ctx)
{
	static int on = -1, ahead;
	if (on < 0)
	{
		const char* e = getenv("BBR_SCRAMBLE"); on = e == NULL || atoi(e) != 0;
		e = getenv("BBR_AHEAD"); ahead = e == NULL || atoi(e) != 0;
	}
	if (on && ahead && (g_win_gl || g_win_vulkan)) { bbr_ahead_wait(ctx); return; }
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
