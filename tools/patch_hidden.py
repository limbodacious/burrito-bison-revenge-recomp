"""BBR_HIDDEN: the still start of the stage is painted once and kept as a picture (1 = on, off by default:
in the fullscreen shop it never kept anything and cost 1-2 fps, Dec 30).

The stage's own commands go onto a tape (as patch_keep.py does for the layers) until the first submit of the frame.
There every draw from the start gets a sum of all it reads: state, place, colour, mesh, pictures. The draws whose sums
have not changed for some frames are painted once more, the stage is copied, and from then on a frame whose first draws
have those sums starts from that copy instead. A sum that differs, or anything that is not understood, a draw
that writes the stencil or the end of the stage's first pass ends the still part: from there on all is painted as before.
patch_time.py runs later and has the bbr_time_* functions.
BBR_HIDDEN_LOG=1 tells every 90 frames how much was left out, and what ended the still part."""

# the tape gets a second reel, for the main command list
HEAD = r"""
// --- The stage's still start (tools/patch_hidden.py) ---
// The main command list goes onto a tape of its own; the two tapes change places while one of its commands is written.
#define HID_MARKS 64      // a stand-in for each pass, so that an ended one is not taken for the open one
static char hid_mark[HID_MARKS];
#define HID_ENC ((WGPUCommandEncoder) (void*) &hid_mark[0])
static __typeof__(g_tape) hid_tape;
static u32 hid_mark_n = 0;
static u32 hid_mesh = 0;                      // the draw that is sent reads the vertex buffer
static uint64_t hid_skip_drawn = 0, hid_skip_work = 0;       // what bbr_spread need not count: most likely left out
static WGPURenderPassEncoder hid_open = NULL; // the pass tape_play goes on in, and leaves open
static inline int hid_is(const void* p) { return (uintptr_t) p - (uintptr_t) hid_mark < HID_MARKS; }
static void hid_swap(void) { const __typeof__(g_tape) t = g_tape; g_tape = hid_tape; hid_tape = t; }
#define HID_TAPE(p, call) do { if (hid_is(p)) { hid_swap(); call; hid_swap(); return; } } while (0)
"""

MAIN = r"""
// --- The stage's still start (tools/patch_hidden.py) ---
#define HID_DRAWS 4096
#define HID_LEAST 20000ull       // corners that are worth a copy of the stage
#define HID_CALM 3               // frames
static WGPURenderPipeline scn_pipeline;
static u32 g_bind_skip;
typedef struct { uint64_t h, drawn, work; u32 op; } HidDraw;      // of the draws up to and with this one
typedef struct
{
	WGPURenderPipeline pipe; u32 ref; WGPUBindGroup group[RP_GROUPS]; WGPUBuffer vb;
	u32 sc[4]; float port[6]; int sc_on, port_on;
} HidState;
static struct
{
	int on, log;                         // on: -1 = not asked yet
	WGPUDevice dev; WGPUTexture tex;     // the copy
	u32 w, h; WGPUTextureFormat format;
	HidDraw* draw; u32 n;                // of the last frame
	HidDraw base; u32 base_n;            // what the copy holds, 0 = nothing
	u32 calm, calm_n, hits, wait, until; // hits: of this copy
	int fits;                            // the last frame began with what the copy holds
	u32 log_n, log_hit, log_made, log_none; const char* why;
} g_hid = { -1 };
static struct { WGPURenderPipeline p; int plain; } hid_pipes[512];
static u32 hid_pipe_n = 0;

// Which pipelines leave the stencil and the depth as they are.
static int hid_env(void);
static void hid_other(const void* d, const void* p) { (void) d; (void) p; }
static void hid_pipe(const void* from, WGPURenderPipeline p)
{
	const WGPURenderPipelineDescriptor* d = (const WGPURenderPipelineDescriptor*) from;
	#define HID_KEEPS(o) ((o) == WGPUStencilOperation_Keep || (int) (o) == 0)
	const WGPUDepthStencilState* z = d->depthStencil;
	const int plain = z == NULL || (z->depthWriteEnabled != WGPUOptionalBool_True
		&& HID_KEEPS(z->stencilFront.passOp) && HID_KEEPS(z->stencilFront.failOp) && HID_KEEPS(z->stencilFront.depthFailOp)
		&& HID_KEEPS(z->stencilBack.passOp) && HID_KEEPS(z->stencilBack.failOp) && HID_KEEPS(z->stencilBack.depthFailOp));
	#undef HID_KEEPS
	if (p == NULL || !hid_env()) return;
	u32 i = 0;
	while (i < hid_pipe_n && hid_pipes[i].p != p) i++;
	if (i == 512) return;              // not known: ends the still part
	hid_pipes[i].p = p; hid_pipes[i].plain = plain;
	if (i == hid_pipe_n) hid_pipe_n++;
}
static int hid_plain(WGPURenderPipeline p)
{
	for (u32 i = 0; i < hid_pipe_n; i++) if (hid_pipes[i].p == p) return hid_pipes[i].plain;
	return 0;
}

static int hid_env(void)
{
	if (g_hid.on < 0)
	{
		g_hid.on = hand_env("BBR_HIDDEN") != 0 && hand_env("BBR_SPLIT") == 0 && PHYS_SAMPLES == 1;
		g_hid.log = hand_env("BBR_HIDDEN_LOG");
	}
	return g_hid.on;
}

// The start of a frame: puts the main command list on the tape, if the copy can be made at all.
static void hid_frame(WebGPURenderContext* ctx)
{
	hid_skip_drawn = hid_skip_work = 0;
	if (hid_tape.op_n != 0) { hid_swap(); tape_play(NULL, 0, g_tape.op_n); tape_clear(); hid_swap(); }   // of a frame that was given up
	if (!hid_env()) return;
	keep_can_open();
	const WGPUTexture t = ctx->main_color_texture;
	const WGPUTextureUsage both = WGPUTextureUsage_CopySrc | WGPUTextureUsage_CopyDst;
	if (g_keep.on <= 0 || g_keep.broken || t == NULL || (wgpuTextureGetUsage(t) & both) != both) return;
	const u32 w = wgpuTextureGetWidth(t), h = wgpuTextureGetHeight(t);
	const WGPUTextureFormat f = wgpuTextureGetFormat(t);
	if (g_hid.draw == NULL) g_hid.draw = (HidDraw*) calloc(HID_DRAWS, sizeof(HidDraw));
	if (g_hid.draw == NULL) { g_hid.on = 0; return; }
	if (g_hid.tex == NULL || g_hid.dev != ctx->device || g_hid.w != w || g_hid.h != h || g_hid.format != f)
	{
		if (g_hid.tex != NULL) wgpuTextureRelease(g_hid.tex);
		WGPUTextureDescriptor d = {0};
		d.label = WGPU_LABEL("stage_still");
		d.dimension = WGPUTextureDimension_2D;
		d.size = (WGPUExtent3D){w, h, 1};
		d.format = f; d.usage = both;
		d.mipLevelCount = 1; d.sampleCount = 1;
		g_hid.tex = wgpuDeviceCreateTexture(ctx->device, &d);
		g_hid.dev = ctx->device; g_hid.w = w; g_hid.h = h; g_hid.format = f;
		g_hid.base_n = g_hid.n = g_hid.calm_n = 0;
		if (g_hid.tex == NULL) { g_hid.on = 0; return; }
	}
	if (g_hid.base_n != 0 && g_hid.fits) { hid_skip_drawn = g_hid.base.drawn; hid_skip_work = g_hid.base.work; }
	wgpuCommandEncoderRelease(ctx->encoder);
	ctx->encoder = HID_ENC;
}

// Adds all that one draw reads to *out. 0 = something is not understood.
static int hid_draw_sum(const WebGPURenderContext* ctx, const HidState* s, const TapeOp* o, uint64_t* out)
{
	const int mesh = o->i & 1u;
	const u32 n = o->u[0], instances = o->u[1], first = o->u[2], instance = o->u[3];
	int cells = 0;
#if SCN
	cells = !mesh && s->pipe != NULL && s->pipe == scn_pipeline;
#endif
	uint64_t h = keep_mix(keep_mix(*out, (uint64_t) (uintptr_t) s->pipe), (uint64_t) n << 32 | instances);
	h = keep_mix(h, (uint64_t) (mesh ? 1 : 2) << 32 | s->ref);
	if (!hid_plain(s->pipe)) { g_hid.why = "a mask"; return 0; }
	if (s->sc_on) h = keep_sum(h, s->sc, sizeof(s->sc));
	if (s->port_on) h = keep_sum(h, s->port, sizeof(s->port));
	g_hid.why = "a draw that is not understood";
	for (int i = 0; i < RP_GROUPS; i++)
	{
		if (s->group[i] == NULL) { h = keep_mix(h, 3); continue; }
		const u32 at = keep_find(&keep_group_at, s->group[i], 0);
		if (at == 0) return 0;
		const KeepGroup* g = &keep_group[at];
		if (g->first != NULL && g->first == ctx->xform_buffer)
		{
			if (!mesh && !cells) return 0;
			h = keep_mix(h, 4);
			continue;
		}
		if (g->wide)
		{
			if (s->group[i] != ctx->fragment_sampler_bg) return 0;
			h = keep_mix(h, 5);          // keep_shape follows what a mesh reads there
			if (!mesh && !cells) return 0;
			continue;
		}
		for (u32 j = 0; j < g->n; j++)
		{
			const KeepEntry* e = &g->e[j];
			if (e->is_tex)
			{
				if (e->tex == 0 || keep_tex[e->tex].id != e->id || e->id == 0) return 0;
				const KeepTex* k = &keep_tex[e->tex];
				h = keep_mix(keep_mix(h, k->id), k->gpu);
				for (u32 u = 0; u < k->units; u++) h = keep_unit_sum(h, &k->unit[u]);
				continue;
			}
			if (e->buf == NULL) { h = keep_mix(h, (uint64_t) (uintptr_t) e->sampler); continue; }
			if (e->size == 0 || e->size > 256) return 0;
			const UpBuf* u = up_find(e->buf);
			if (u != NULL)
			{
				if (e->off < u->from || e->off - u->from + e->size > u->size) return 0;
				h = keep_sum(h, u->now + (e->off - u->from), (size_t) e->size);
				continue;
			}
			const u32 b = keep_find(&keep_buf_at, e->buf, 0);
			if (b == 0 || keep_buf[b].id == 0) return 0;
			h = keep_unit_sum(keep_mix(h, keep_buf[b].id), &keep_buf[b].unit);
		}
	}
	if (mesh)
	{
		if (instances != 1 || s->vb != ctx->vertex_buffer || !keep_shape(ctx, &h, first, n, instance)) return 0;
	}
	else
	{
		h = keep_mix(h, (uint64_t) first << 32 | instance);
		if (cells)
		{
			const u32* v = keep_vertices(ctx, (size_t) instance + g_bind_skip, instances);
			if (v == NULL) return 0;
			h = keep_sum(h, v, (size_t) instances * 16);
		}
	}
	*out = h;
	return 1;
}

static void hid_follow(HidState* s, const TapeOp* o)
{
	switch (o->op)
	{
	case TAPE_PIPE: s->pipe = (WGPURenderPipeline) o->obj; break;
	case TAPE_REF: s->ref = o->i; break;
	case TAPE_GROUP: s->group[o->i] = (WGPUBindGroup) o->obj; break;
	case TAPE_VBUF: s->vb = (WGPUBuffer) o->obj; break;
	case TAPE_SCISSOR: memcpy(s->sc, o->u, sizeof(s->sc)); s->sc_on = 1; break;
	case TAPE_PORT: memcpy(s->port, o->f, sizeof(s->port)); s->port_on = 1; break;
	default: break;
	}
}

// Sums up the draws from the start on, as far as they are those of the last frame (new ones after its last: all).
// Returns how many are the same.
static u32 hid_sums(WebGPURenderContext* ctx)
{
	const u32 before = g_hid.n;
	g_hid.n = 0;
	g_hid.why = "the first pass is not the stage's";
	const TapePass* p = &g_tape.pass[0];
	if (g_tape.op_n == 0 || g_tape.op[0].op != TAPE_BEGIN || g_tape.op[0].i != 0 || p->d.colorAttachmentCount != 1
	    || p->c[0].view != ctx->surface_view || p->c[0].resolveTarget != NULL || p->c[0].loadOp != WGPULoadOp_Clear
	    || p->d.depthStencilAttachment == NULL || p->z.stencilLoadOp != WGPULoadOp_Clear || p->z.stencilClearValue != 0) return 0;
	g_keep.ctx = ctx;
	g_keep.xform = up_find(ctx->xform_buffer); g_keep.color = up_find(ctx->color_buffer);
	g_keep.inv = up_find(ctx->inv_mat_buffer); g_keep.sizes = up_find(ctx->bitmap_sizes_buffer);
	g_keep.cxform = up_find(ctx->cxform_buffer); g_keep.vertex = up_find(ctx->vertex_buffer);
	if (mesh_on < 0) mesh_on = !(getenv("BBR_SUMS") != NULL && atoi(getenv("BBR_SUMS")) == 0);
	if (++mesh_take == 0) { memset(mesh_sum, 0, sizeof(mesh_sum)); mesh_take = 1; }
	uint64_t h = keep_mix(keep_sum(1, &p->c[0].clearValue, sizeof(p->c[0].clearValue)), keep_static), drawn = 0;
	HidState s = {0};
	u32 same = 0;
	for (u32 k = 1; k < g_tape.op_n; k++)
	{
		const TapeOp* o = &g_tape.op[k];
		if (o->op == TAPE_BEGIN || o->op == TAPE_END || o->op == TAPE_COPY) { g_hid.why = "the end of the pass"; break; }
		if (o->op != TAPE_DRAW) { hid_follow(&s, o); continue; }
		if (g_hid.n == HID_DRAWS) { g_hid.why = "too many draws"; break; }
		if (!hid_draw_sum(ctx, &s, o, &h)) break;
		drawn += (uint64_t) o->u[0] * o->u[1];
		HidDraw* d = &g_hid.draw[g_hid.n];
		const int was = g_hid.n < before, is = was && d->h == h;
		*d = (HidDraw) { h, drawn, (uint64_t) (o->i >> 1) << 10, k };
		g_hid.n++;
		if (is) same = g_hid.n;
		else if (was) { g_hid.why = "a draw that changed"; break; }
	}
	return same;
}

// What is wanted after the ops before `to`; held on to, the tape lets go of it.
static HidState hid_state(u32 to)
{
	HidState s = {0};
	for (u32 k = 1; k < to; k++) hid_follow(&s, &g_tape.op[k]);
	if (s.pipe != NULL) wgpuRenderPipelineAddRef(s.pipe);
	if (s.vb != NULL) wgpuBufferAddRef(s.vb);
	for (int i = 0; i < RP_GROUPS; i++) if (s.group[i] != NULL) wgpuBindGroupAddRef(s.group[i]);
	return s;
}

static void hid_copy(WGPUCommandEncoder e, WGPUTexture from, WGPUTexture to)
{
	WGPUTexelCopyTextureInfo a = {0}, b = {0};
	a.texture = from; b.texture = to;
	a.aspect = b.aspect = WGPUTextureAspect_All;
	const WGPUExtent3D size = { g_hid.w, g_hid.h, 1 };
	(wgpuCommandEncoderCopyTextureToTexture)(e, &a, &b, &size);
}

// The stage's pass again, over what is there, with the state s. Lets go of s.
static void hid_begin(WebGPURenderContext* ctx, WGPUCommandEncoder e, HidState* s)
{
	WGPURenderPassColorAttachment c = {0};
	c.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
	c.view = ctx->surface_view;
	c.loadOp = WGPULoadOp_Load; c.storeOp = WGPUStoreOp_Store;
	WGPURenderPassDepthStencilAttachment z = {0};
	z.view = ctx->depth_stencil_view;
	z.stencilLoadOp = WGPULoadOp_Clear;      // no draw before this one wrote it
	z.stencilStoreOp = WGPUStoreOp_Store;
	WGPURenderPassDescriptor d = {0};
	d.label = WGPU_LABEL("render_pass");
	d.colorAttachmentCount = 1; d.colorAttachments = &c; d.depthStencilAttachment = &z;
	bbr_freeze_step(e, &d);
	win_recover_pass(d.label.data);
	const WGPURenderPassEncoder p = bbr_time_begin(e, &d);
	if (s->pipe != NULL)
	{
		bbr_time_set(p, s->pipe);
		(wgpuRenderPassEncoderSetPipeline)(p, s->pipe);
		wgpuRenderPipelineRelease(s->pipe);
	}
	(wgpuRenderPassEncoderSetStencilReference)(p, s->ref);
	for (u32 i = 0; i < RP_GROUPS; i++)
	{
		if (s->group[i] == NULL) continue;
		(wgpuRenderPassEncoderSetBindGroup)(p, i, s->group[i], 0, NULL);
		(wgpuBindGroupRelease)(s->group[i]);
	}
	if (s->vb != NULL)
	{
		(wgpuRenderPassEncoderSetVertexBuffer)(p, 0, s->vb, 0, WGPU_WHOLE_SIZE);
		(wgpuBufferRelease)(s->vb);
	}
	if (s->sc_on) (wgpuRenderPassEncoderSetScissorRect)(p, s->sc[0], s->sc[1], s->sc[2], s->sc[3]);
	if (s->port_on) (wgpuRenderPassEncoderSetViewport)(p, s->port[0], s->port[1], s->port[2], s->port[3], s->port[4], s->port[5]);
	hid_open = p;
}

// Before the first submit of a frame, after up_flush, with no pass open: makes the real command list of the tape.
static void hid_settle(WebGPURenderContext* ctx)
{
	if (ctx->encoder != HID_ENC) return;
	hid_skip_drawn = hid_skip_work = 0;
	const WGPUCommandEncoder e = ctx->encoder = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);
	hid_swap();
	const u32 end = g_tape.op_n, same = g_keep.broken ? 0 : hid_sums(ctx);
	if (g_keep.broken) g_hid.n = 0;
	const int hit = g_hid.base_n != 0 && g_hid.base_n <= g_hid.n && g_hid.draw[g_hid.base_n - 1].h == g_hid.base.h;
	u32 make = 0;
	if (hit) g_hid.hits++;
	else if (g_hid.base_n != 0 && g_hid.hits != 0)
	{
		// a copy that was of little use: the next one comes later
		g_hid.wait = g_hid.hits >= 12 ? 0 : g_hid.wait == 0 ? 6 : g_hid.wait < 90 ? g_hid.wait * 2 : g_hid.wait;
		g_hid.until = g_up_frame + g_hid.wait;
		g_hid.hits = 0;
	}
	if (g_hid.calm_n == 0 || same < g_hid.calm) g_hid.calm = same;
	if (++g_hid.calm_n >= HID_CALM)
	{
		const u32 c = g_hid.calm;
		g_hid.calm_n = 0;
		if (c != 0 && (int) (g_up_frame - g_hid.until) >= 0)
		{
			const HidDraw* d = &g_hid.draw[c - 1];
			const uint64_t drawn = hit ? g_hid.base.drawn : 0, work = hit ? g_hid.base.work : 0;
			if (d->drawn >= drawn + HID_LEAST || d->work >= work + 8000000ull) make = c;
		}
	}
	g_hid.fits = hit || make != 0;
	u32 at = 0;
	if (hit)
	{
		at = g_hid.draw[g_hid.base_n - 1].op + 1;
		HidState s = hid_state(at);
		hid_copy(e, g_hid.tex, ctx->main_color_texture);
		hid_begin(ctx, e, &s);
		const WGPURenderPassEncoder p = hid_open;
		hid_open = NULL;
		tape_play(NULL, 0, at);
		hid_open = p;
		// what bbr_scramble_wait goes by: these were not drawn
		bbr_spread_drawn -= g_hid.base.drawn < bbr_spread_drawn ? g_hid.base.drawn : bbr_spread_drawn;
		g_hid.log_hit++;
	}
	if (make != 0)
	{
		const u32 to = g_hid.draw[make - 1].op + 1;
		HidState s = hid_state(to);
		tape_play(e, at, to);
		(wgpuRenderPassEncoderEnd)(hid_open);
		(wgpuRenderPassEncoderRelease)(hid_open);
		hid_open = NULL;
		hid_copy(e, ctx->main_color_texture, g_hid.tex);
		hid_begin(ctx, e, &s);
		g_hid.base = g_hid.draw[make - 1];
		g_hid.base_n = make;
		g_hid.hits = 0;
		g_hid.log_made++;
		at = to;
	}
	tape_play(e, at, end);
	tape_clear();
	hid_swap();
	if (!hit) g_hid.log_none++;
	if (g_hid.log > 0 && ++g_hid.log_n % 90 == 0)
	{
		const HidDraw* d = g_hid.n != 0 ? &g_hid.draw[g_hid.n - 1] : NULL;
		fprintf(stderr, "still: %u frames from the copy, %u in full, %u copies made; it holds %u draws, %llu corners; now %u draws are the same,"
		        " %u known with %llu corners, then %s\n", g_hid.log_hit, g_hid.log_none, g_hid.log_made, g_hid.base_n,
		        (unsigned long long) (g_hid.base_n != 0 ? g_hid.base.drawn : 0), same, g_hid.n, (unsigned long long) (d != NULL ? d->drawn : 0), g_hid.why);
		g_hid.log_hit = g_hid.log_none = g_hid.log_made = 0;
	}
}
"""

STEPS = [
    ("static void* tape_room(void* list,", HEAD + "\nstatic void* tape_room(void* list,"),
    # the main list's commands go onto its own tape
    ("	if (e != TAPE_ENC) { bbr_freeze_step(e, d);",
     """	if (hid_is(e))
	{
		hid_swap(); tape_begin(TAPE_ENC, d); hid_swap();
		return (WGPURenderPassEncoder) (void*) &hid_mark[1 + hid_mark_n++ % (HID_MARKS - 1)];
	}
	if (e != TAPE_ENC) { bbr_freeze_step(e, d);"""),
    ("	if (p != TAPE_PASS) wgpuRenderPassEncoderEnd(p); else",
     "	HID_TAPE(p, tape_end(TAPE_PASS));\n	if (p != TAPE_PASS) wgpuRenderPassEncoderEnd(p); else"),
    ("{ if (p != TAPE_PASS) wgpuRenderPassEncoderRelease(p); }",
     "{ if (p != TAPE_PASS && !hid_is(p)) wgpuRenderPassEncoderRelease(p); }"),
    ("	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetPipeline(p, x);", "	HID_TAPE(p, tape_pipe(TAPE_PASS, x));\n	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetPipeline(p, x);"),
    ("	if (p != TAPE_PASS) wgpuRenderPassEncoderSetStencilReference(p, r);",
     "	HID_TAPE(p, tape_ref(TAPE_PASS, r));\n	if (p != TAPE_PASS) wgpuRenderPassEncoderSetStencilReference(p, r);"),
    ("	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetBindGroup(p, i, g, 0, NULL); return; }",
     "	HID_TAPE(p, tape_group(TAPE_PASS, i, g));\n	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetBindGroup(p, i, g, 0, NULL); return; }"),
    ("	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetVertexBuffer(p, 0, b, 0, WGPU_WHOLE_SIZE); return; }",
     "	HID_TAPE(p, tape_vbuf(TAPE_PASS, b));\n	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetVertexBuffer(p, 0, b, 0, WGPU_WHOLE_SIZE); return; }"),
    ("	if (p == TAPE_PASS) { TapeOp* o = tape_add(op, 0);",
     """	HID_TAPE(p, tape_four(TAPE_PASS, op, a, b, c, d);
		g_tape.op[g_tape.op_n - 1].i = hid_mesh | (u32) (bbr_spread_work >> 10 < 0x3FFFFFFFu ? bbr_spread_work >> 10 : 0x3FFFFFFFu) << 1);
	if (p == TAPE_PASS) { TapeOp* o = tape_add(op, 0);"""),
    ("	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetViewport(p, x, y, w, h, a, b); return; }",
     "	HID_TAPE(p, tape_port(TAPE_PASS, x, y, w, h, a, b));\n	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetViewport(p, x, y, w, h, a, b); return; }"),
    ("	if (e != TAPE_ENC) { wgpuCommandEncoderCopyTextureToTexture(e, from, to, size); return; }",
     "	HID_TAPE(e, tape_copy(TAPE_ENC, from, to, size));\n	if (e != TAPE_ENC) { wgpuCommandEncoderCopyTextureToTexture(e, from, to, size); return; }"),
    ("	tape_four(g_rp.pass, TAPE_DRAW, n, 1, g_rp.first, g_rp.instance);\n",
     "	hid_mesh = 1;\n	tape_four(g_rp.pass, TAPE_DRAW, n, 1, g_rp.first, g_rp.instance);\n	hid_mesh = 0;\n"),
    # the player can go on in a pass that is open, and leave one open
    ("	WGPURenderPassEncoder p = NULL;\n	for (u32 k = from; k < to; k++)\n",
     "	WGPURenderPassEncoder p = hid_open;\n	hid_open = NULL;\n	for (u32 k = from; k < to; k++)\n"),
    ("bbr_timed((p)->label, from_); made_; })", "bbr_timed((p)->label, from_); _Generic(made_, WGPURenderPipeline: hid_pipe, default: hid_other)(p, made_); made_; })"),
    # the copy goes into the stage
    ("		d.usage = WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_CopySrc | WGPUTextureUsage_TextureBinding;\n"
     "		d.mipLevelCount = 1; d.sampleCount = 1;\n		win_gl_watch(",
     "		d.usage = WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_CopySrc | WGPUTextureUsage_TextureBinding;\n"
     "		if (hid_env()) d.usage |= WGPUTextureUsage_CopyDst;\n"
     "		d.mipLevelCount = 1; d.sampleCount = 1;\n		win_gl_watch("),
    ("	if (g_win_gl) surf_config.usage = WGPUTextureUsage_RenderAttachment;\n",
     """	if (hid_env() && !g_win_gl)
	{
		WGPUSurfaceCapabilities can = {0};
		if (wgpuSurfaceGetCapabilities(ctx->surface, ctx->adapter, &can) == WGPUStatus_Success)
		{
			surf_config.usage |= can.usages & WGPUTextureUsage_CopyDst;
			wgpuSurfaceCapabilitiesFreeMembers(can);
		}
	}
	if (g_win_gl) surf_config.usage = WGPUTextureUsage_RenderAttachment;
"""),
    ("	g_hand_dev = ctx->device; g_hand_queue = ctx->queue;\n",
     "	g_hand_dev = ctx->device; g_hand_queue = ctx->queue;\n	hid_frame(ctx);\n"),
    # both places that submit the main list
    ("	dyn_vtx_free_old();\n\n	wgpuRenderPassEncoderEnd(ctx->render_pass);\n",
     "	dyn_vtx_free_old();\n\n	wgpuRenderPassEncoderEnd(ctx->render_pass);\n	hid_settle(ctx);\n"),
    ("	up_flush(ctx->queue);\n	WGPUCommandBuffer sent[",
     "	up_flush(ctx->queue);\n	hid_settle(ctx);\n	WGPUCommandBuffer sent["),
    ("(bbr_spread_up < max_up && bbr_spread_drawn < max_drawn && bbr_spread_work < 64000000ull)) return;",
     "(bbr_spread_up < max_up && bbr_spread_drawn < max_drawn + hid_skip_drawn && bbr_spread_work < 64000000ull + hid_skip_work)) return;"),
    ("i + 6 <= n && bbr_spread_work < 64000000ull;", "i + 6 <= n && bbr_spread_work < 64000000ull + hid_skip_work;"),
]


def apply(t):
    def once(old, new):
        nonlocal t
        assert t.count(old) == 1, ("patch_hidden", t.count(old), old[:90])
        t = t.replace(old, new)
    for old, new in STEPS:
        once(old, new)
    # an open pass is left for the next call
    a = t.index("static void tape_play(WGPUCommandEncoder e, u32 from, u32 to)")
    b = t.index("static void tape_clear(void)", a)
    body = t[a:b].rstrip()
    assert body.endswith("\t\t}\n\t}\n}"), body[-40:]
    t = t[:a] + body[:-1] + "\thid_open = p;\n}\n" + t[b:]
    once("#define wgpuDeviceCreateTexture(d, x) keep_new_tex(d, x)\n", MAIN + "\n#define wgpuDeviceCreateTexture(d, x) keep_new_tex(d, x)\n")
    return t
