"""BBR_CPU: less processor work a picture (0 = as before).

1. Writes that change nothing are not sent (the CPU copy equals the chip's buffer outside the marked blocks), long
   writes are compared block by block, and near blocks go in one call: on OpenGL each call has a price of its own.
2. The part of the vertex buffer where finished shapes stay ("home") was emptied in every picture once the shapes in
   use did not fit, and all of them were copied again. It now grows once (32 MB more on the chip and in memory, not with
   BBR_LOWMEM), and is emptied at most every HOME_REST pictures; what does not fit goes with the picture, as before.
3. keep_mesh_sum read every vertex and band row of every filtered layer in every picture. What lies in "home" does not
   change until that is emptied, so its sum is remembered; colours, gradients and bitmaps are still read each time.
"""

SWITCH = """static int up_diff = 0;
static int bbr_cpu(void)   // patch_cpu.py
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_CPU"); on = !(e != NULL && atoi(e) == 0); }
	return on;
}
static u32 hqs_home_used, hqs_home_gen;
"""

WRITE_OLD = """	if (up_diff && memcmp(u->now + at, data, n) == 0) return;
	memcpy(u->now + at, data, n);
	up_mark(u, at, n);
	bbr_spread_up += n;
"""
WRITE_NEW = """	if (up_diff && bbr_cpu())
	{
		// Counted as before, changed or not: bbr_spread and the freeze step cut where they did.
		bbr_spread_up += n;
		for (size_t i = 0; i < n;)
		{
			const size_t left = ((((at + i) >> u->shift) + 1) << u->shift) - (at + i), m = left < n - i ? left : n - i;
			if (memcmp(u->now + at + i, (const u8*) data + i, m) != 0)
			{
				memcpy(u->now + at + i, (const u8*) data + i, m);
				up_mark(u, at + i, m);
			}
			i += m;
		}
		return;
	}
""" + WRITE_OLD

GEO = """// patch_cpu.py: keep_mesh_sum in two parts, what the mesh is and what it is painted with. The first is remembered for
// a mesh in the part of the buffer that does not change (hqs_home_gen); the value is the same either way.
#define GEO_SLOTS 2048
#define GEO_PAINTS 24
typedef struct { u32 first, n, gen, paints; uint64_t sum; u32 paint[GEO_PAINTS][2]; } KeepGeo;
static uint64_t keep_mesh_geo(const WebGPURenderContext* ctx, u32 first, u32 n)
{
	static KeepGeo* geo = NULL;
	KeepGeo* g = NULL;
	uint64_t h = 1, paint = 2;
	if (n != 0 && first >= ctx->dynamic_vertex_base && (size_t) (first - ctx->dynamic_vertex_base) + n <= hqs_home_used)
	{
		if (geo == NULL) geo = (KeepGeo*) calloc(GEO_SLOTS, sizeof(KeepGeo));
		if (geo != NULL) g = &geo[(keep_mix(n, first) >> 20) % GEO_SLOTS];
	}
	if (g != NULL && g->gen == hqs_home_gen && g->first == first && g->n == n)
	{
		for (u32 i = 0; i < g->paints; i++) if (!keep_paint(ctx, &paint, g->paint[i][0], g->paint[i][1])) return 0;
		h = keep_mix(g->sum, paint);
		return h != 0 ? h : 1;
	}
	const u32* v = keep_vertices(ctx, first, n);
	if (v == NULL) return 0;
	if (g != NULL) g->n = 0;   // not whole yet
	u32 last_type = ~0u, last_y = 0, head = ~0u, paints = 0;
	for (u32 i = 0; i < n; i++, v += 4)
	{
		const u32 x = v[2], type = x & 0xFFu;
		u32 y = v[3];
		h = keep_mix(keep_mix(h, (uint64_t) v[1] << 32 | v[0]), x);
		if ((x & 0xA0000u) == 0xA0000u)     // a band: HQS_VS_HEAD
		{
			const u32* b = keep_vertices(ctx, y, 1);
			if (b == NULL) return 0;
			const u32 k = b[1] & 0xFFu;
			if (y != head)
			{
				head = y;
				h = keep_sum(h, b + 1, 12);
				if ((b[1] >> 30) != 0)
				{
					const u32* t = keep_vertices(ctx, (size_t) y + 1, k);
					if (t == NULL) return 0;
					h = keep_sum(h, t, (size_t) k * 16);
				}
				const size_t rows = (size_t) (b[2] >> 16) * k;
				const u32* r = keep_vertices(ctx, (size_t) y + (b[3] >> 17), rows);
				if (r == NULL) return 0;
				h = keep_sum(h, r, rows * 16);
			}
			if ((b[1] & 0x40000000u) != 0)
			{
				b = keep_vertices(ctx, (size_t) y + 1 + k + ((x >> 20) & 0x1Fu), 1);
				if (b == NULL) return 0;
			}
			y = b[0];
		}
		if (type == last_type && y == last_y) continue;
		last_type = type; last_y = y;
		h = keep_mix(h, 0x7061696E74ull);   // the next paint begins at this vertex
		if (!keep_paint(ctx, &paint, type, y)) return 0;
		if (g != NULL && paints < GEO_PAINTS) { g->paint[paints][0] = type; g->paint[paints][1] = y; }
		paints++;
	}
	if (g != NULL && paints <= GEO_PAINTS) { g->first = first; g->n = n; g->gen = hqs_home_gen; g->paints = paints; g->sum = h; }
	h = keep_mix(h, paint);
	return h != 0 ? h : 1;
}

"""

HOME = """// patch_cpu.py: "home" was full in the last picture. Called before anything of the new one is staged.
#define HOME_REST 45
static void hqs_home_next(WebGPURenderContext* ctx)
{
	static u32 emptied = 0;   // g_up_frame then
	const int soon = emptied != 0 && g_up_frame - emptied < HOME_REST;
	if (bbr_cpu() && soon)
	{
		static int tried = 0;
		const char* low = getenv("BBR_LOWMEM");
		if (tried || (low != NULL && atoi(low) != 0)) return;   // stays full: the rest goes with the picture
		// Full again so soon: the shapes in use do not fit. Twice the room, once.
		const u32 more = 2 * HQS_HOME;
		if (dyn_vtx_limit < 2 * more || ctx->dynamic_vertex_used > HQS_HOME + more / 2) return;
		tried = 1;
		if (dyn_vtx_cap < 2 * more && !dyn_vtx_resize(ctx, 2 * more)) return;
		hqs_home_size = more;   // what is there stays there
		hqs_home_full = 0;
		fprintf(stderr, "shapes: home is now %u MB\\n", more >> 16);
		return;
	}
	hqs_home_full = 0; hqs_home_used = 0; hqs_home_gen++;
	emptied = g_up_frame;
}

static void create_buffers_and_upload(WebGPURenderContext* ctx)
{"""

EDITS = [
    ("static int up_diff = 0;\n", SWITCH),
    (WRITE_OLD, WRITE_NEW),
    ("	const size_t gap = UP_GAP >> u->shift;\n", "	const size_t gap = (bbr_cpu() ? 32768u : UP_GAP) >> u->shift;\n"),
    ("""		up_diff = getenv("SWF_PARTIAL_UPLOAD") != NULL && getenv("SWF_PARTIAL_UPLOAD")[0] == '1';\n""",
     """		up_diff = getenv("SWF_PARTIAL_UPLOAD") != NULL ? getenv("SWF_PARTIAL_UPLOAD")[0] == '1' : bbr_cpu();\n"""),
    ("// A glow draws the same mesh several times a frame.", GEO + "// A glow draws the same mesh several times a frame."),
    ("		sum = keep_mesh_sum(ctx, first, n);\n", "		sum = bbr_cpu() ? keep_mesh_geo(ctx, first, n) : keep_mesh_sum(ctx, first, n);\n"),
    ("#define HQS_HOME 1048576u\n", "static u32 hqs_home_size = 1048576u;   // patch_cpu.py: may double\n#define HQS_HOME hqs_home_size\n"),
    ("static void create_buffers_and_upload(WebGPURenderContext* ctx)\n{", HOME),
    ("""	ctx->dynamic_vertex_used = dyn_vtx_cap > HQS_HOME ? HQS_HOME : 0;
	if (hqs_home_full) { hqs_home_full = 0; hqs_home_used = 0; hqs_home_gen++; }
""", """	if (hqs_home_full) hqs_home_next(ctx);
	ctx->dynamic_vertex_used = dyn_vtx_cap > HQS_HOME ? HQS_HOME : 0;
"""),
]


def apply(t):
    for old, new in EDITS:
        assert t.count(old) == 1, f"patch_cpu: {t.count(old)} x {old[:70]!r}"
        t = t.replace(old, new)
    return t
