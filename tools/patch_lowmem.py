"""Less memory, shorter cleanup pauses (BBR_LOWMEM=1) and a memory log (BBR_MEMLOG=<seconds>). Both off by default.

patch_win.py calls apply(rel, text) last on avm2_gc.c, render_webgpu.c and audio.c (all three: the log in the
renderer reads counts from the other two). Other files come back unchanged.

LOWMEM: the collector runs after 80,000 new things (not 200,000) and frees 10,000 a frame (not 25,000), so each
pause has fewer new strings to sort and free, but there are more pauses; and the kept-shapes cache stops at 96 MB
(not 192). AVM2_GC_MAX_ENROLL, AVM2_GC_SWEEP_BUDGET and BBR_HQS_MB still override. Not run: compare pause totals.
MEMLOG: a line to memory.log beside the program (and stderr) every <seconds>.
"""
import pathlib

GC = [
    ('\tif (getenv("AVM2_GC_TIME") != NULL) g_gc_time = 1;\n', '''	const char* low = getenv("BBR_LOWMEM");
	if (low != NULL && atoi(low) != 0 && g_gc_sweep_budget != 0)   // 0 = the stress mode, leave it
	{
		if (ec == NULL || ec[0] == '\\0') g_gc_enroll_cap = 80000;
		if (sb == NULL || sb[0] == '\\0') g_gc_sweep_budget = 10000;
	}
''', 'before'),
    ('void avm2_gc_maybe_collect(Avm2Context* ctx)\n{\n', 'size_t g_bbr_heap_used;   // for the memory log in render_webgpu.c\n', 'before'),
    ('void avm2_gc_maybe_collect(Avm2Context* ctx)\n{\n', '\tg_bbr_heap_used = heap_allocated_bytes(ctx->app);\n', 'after'),
]

LOG = r'''
// --- BBR_MEMLOG=<seconds> (tools/patch_lowmem.py): what grows in a long play ---
extern uint32_t avm2_gc_live_objects(void);
extern uint32_t avm2_gc_live_strings(void);
extern uint64_t avm2_gc_live_bytes(void);
extern size_t g_bbr_pcm_bytes;   // audio.c
extern size_t g_bbr_heap_used;   // avm2_gc.c
typedef struct { unsigned long cb, faults; size_t peak_ws, ws, q[4], pagefile, peak_pagefile, own; } BbrProcMem;
extern int __stdcall K32GetProcessMemoryInfo(void* process, void* out, unsigned long size);

static void bbr_memlog(WebGPURenderContext* ctx)
{
	static int every = -1;
	static uint64_t start, next;
	if (every < 0) { const char* e = getenv("BBR_MEMLOG"); every = e != NULL && atoi(e) > 0 ? atoi(e) : 0; }
	if (every == 0 || ctx == NULL) return;
	const uint64_t now = SDL_GetTicks();
	if (now < next) return;
	if (next == 0) start = now;
	next = now + (uint64_t) every * 1000;
	BbrProcMem m;
	memset(&m, 0, sizeof(m));
	m.cb = sizeof(m);
	K32GetProcessMemoryInfo((void*) (intptr_t) -1, &m, sizeof(m));
	WGPUGlobalReport r;
	memset(&r, 0, sizeof(r));
	wgpuGenerateReport(ctx->instance, &r);
	double pools = 0;   // without mips
	for (int i = 0; i < BITMAP_POOL_COUNT; i++)
		pools += 4.0 * ctx->bitmap_pools[i].w * ctx->bitmap_pools[i].h * ctx->bitmap_pools[i].layers;
	const double mb = 1.0 / (1024 * 1024);
	char line[640];
	const int n = snprintf(line, sizeof(line), "[mem] %llu s: ram %.0f private %.0f peak %.0f MB; heap %.0f MB"
		" (live after last cleanup: %u objects, %u strings, %.0f MB); shapes kept %.0f MB; stroke slots %u; bitmap layers %.0f MB;"
		" sounds %.0f MB; graphics textures %zu views %zu buffers %zu groups %zu; addresses seen tex %u view %u buf %u group %u\n",
		(unsigned long long) ((now - start) / 1000), m.ws * mb, m.own * mb, m.peak_ws * mb, g_bbr_heap_used * mb,
		avm2_gc_live_objects(), avm2_gc_live_strings(), avm2_gc_live_bytes() * mb, hqs_kept_bytes * mb, stroke_snap_cache_slots, pools * mb,
		g_bbr_pcm_bytes * mb, r.hub.textures.numAllocated, r.hub.textureViews.numAllocated, r.hub.buffers.numAllocated,
		r.hub.bindGroups.numAllocated, keep_tex_at.n, keep_view_at.n, keep_buf_at.n, keep_group_at.n);
	if (n <= 0) return;
	fputs(line, stderr);
	const char* base = SDL_GetBasePath();
	char path[1024];
	snprintf(path, sizeof(path), "%smemory.log", base != NULL ? base : "");
	SDL_IOStream* f = SDL_IOFromFile(path, "a");
	if (f == NULL) return;
	SDL_WriteIO(f, line, strlen(line));
	SDL_CloseIO(f);
}
'''

HQS = '''static size_t bbr_hqs_max(void)
{
	static size_t max = 0;
	if (max == 0)
	{
		const char* low = getenv("BBR_LOWMEM");
		const char* mb = getenv("BBR_HQS_MB");
		max = (size_t) (mb != NULL && atoi(mb) > 0 ? atoi(mb) : low != NULL && atoi(low) != 0 ? 96 : 192) << 20;
	}
	return max;
}
#define HQS_KEPT_MAX bbr_hqs_max()   // bytes; then the cache starts again'''

RENDER = [
    ('#define HQS_KEPT_MAX (192u << 20)   // bytes; then the cache starts again', HQS, 'replace'),
    ('void render_webgpu_open_pass(WebGPURenderContext* ctx)\n{', 'static void bbr_memlog(WebGPURenderContext* ctx);\n', 'before'),
    ('\thqs_clock++;\n', '\tbbr_memlog(ctx);\n', 'after'),
]

AUDIO = [
    ('static BbrPcm* g_bbr_pcm;   // only touched with the lock held\n', 'size_t g_bbr_pcm_bytes;   // for the memory log\n', 'before'),
    ('\tp->next = g_bbr_pcm;\n\tg_bbr_pcm = p;\n', '\tg_bbr_pcm_bytes += p->samples * (size_t) p->channels * sizeof(s16);\n', 'after'),
]


def apply(rel, text):
    name = pathlib.Path(rel).name
    steps = {'avm2_gc.c': GC, 'render_webgpu.c': RENDER, 'audio.c': AUDIO}.get(name)
    if steps is None or 'BBR_LOWMEM' in text or 'g_bbr_pcm_bytes' in text:
        return text
    for anchor, add, how in steps:
        n = text.count(anchor)
        assert n == 1, f"{name}: {n} of {anchor[:60]!r}"
        text = text.replace(anchor, add + anchor if how == 'before' else anchor + add if how == 'after' else add)
    return text + LOG if name == 'render_webgpu.c' else text
