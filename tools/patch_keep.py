"""A filter or blend layer that would come out exactly as last time is not painted again: its textures still
hold it. The shop alone paints the same glows 45 times a second otherwise. Runs on render_webgpu.c after all
the other patches.

Each layer that is painted while the stage's pass is parked (g_side) is a segment. Its commands do not go to
the graphics library but onto a tape in memory (tape_*). A command list that is recorded and then thrown away
unsent must never happen: the library does not give its memory back (13 MB a frame in the shop, then a crash).
At the end of the frame the segments that have to run are played from the tape into one command list.
While a segment is recorded, everything the graphics card would read for it is noted. When the frame is
sent, that is summed up with the data itself: vertices, bands, matrices, colours, gradients, pictures. The
same sum as when these textures were last painted: the segment is left out. Anything that is not understood
means the layer is painted, as before.

BBR_KEEP=0 turns it off. BBR_KEEP_LOG=1 prints how many layers were painted and left out.

Bind groups of filter draws are kept too (group_*), by what they are made of, and handed out again: a layer that
is left out still asks for all of its groups. What has an id here (views, buffers) counts by id, never by address.
Layouts and samplers have none: their groups are dropped before they are released, so an address is never old.
Letting go of a view, buffer, layout or sampler drops its groups at once, so no old texture is held.
BBR_GROUPS=0 makes every group anew, as before. BBR_SUMS=0 sums up the same mesh again for each draw of a frame."""

TAPE = r"""
// --- The tape: a layer's commands, kept until it is known whether they have to run (tools/patch_keep.py) ---
enum { TAPE_BEGIN, TAPE_END, TAPE_PIPE, TAPE_REF, TAPE_GROUP, TAPE_VBUF, TAPE_SCISSOR, TAPE_PORT, TAPE_DRAW, TAPE_COPY };
typedef struct { u32 op, i; union { void* obj; u32 u[4]; float f[6]; }; } TapeOp;
typedef struct { WGPURenderPassDescriptor d; WGPURenderPassColorAttachment c[4]; WGPURenderPassDepthStencilAttachment z; } TapePass;
typedef struct { WGPUTexelCopyTextureInfo from, to; WGPUExtent3D size; } TapeCopy;
static struct { TapeOp* op; TapePass* pass; TapeCopy* copy; u32 op_n, op_cap, pass_n, pass_cap, copy_n, copy_cap; } g_tape;
static char tape_mark[2];      // stand-ins: what the rest of the renderer holds while a layer goes onto the tape
#define TAPE_ENC ((WGPUCommandEncoder) (void*) &tape_mark[0])
#define TAPE_PASS ((WGPURenderPassEncoder) (void*) &tape_mark[1])

static void* tape_room(void* list, u32 n, u32* cap, size_t one)
{
	if (n < *cap) return list;
	*cap = *cap ? *cap * 2 : 256;
	list = realloc(list, *cap * one);
	if (list == NULL) { fprintf(stderr, "ERROR tape: out of memory\n"); abort(); }
	return list;
}

static TapeOp* tape_add(u32 op, u32 i)
{
	g_tape.op = (TapeOp*) tape_room(g_tape.op, g_tape.op_n, &g_tape.op_cap, sizeof(*g_tape.op));
	TapeOp* o = &g_tape.op[g_tape.op_n++];
	memset(o, 0, sizeof(*o));
	o->op = op; o->i = i;
	return o;
}

// Everything on the tape is held on to: the renderer may let go of it before the frame is sent.
static WGPURenderPassEncoder tape_begin(WGPUCommandEncoder e, const WGPURenderPassDescriptor* d)
{
	if (e != TAPE_ENC) return wgpuCommandEncoderBeginRenderPass(e, d);
	if (d->colorAttachmentCount > 4) { fprintf(stderr, "ERROR tape: more than 4 colour targets\n"); abort(); }
	g_tape.pass = (TapePass*) tape_room(g_tape.pass, g_tape.pass_n, &g_tape.pass_cap, sizeof(*g_tape.pass));
	TapePass* p = &g_tape.pass[g_tape.pass_n];
	memset(p, 0, sizeof(*p));
	p->d = *d;                                   // its pointers are set when it is played: the list can move
	for (size_t i = 0; i < d->colorAttachmentCount; i++)
	{
		p->c[i] = d->colorAttachments[i];
		if (p->c[i].view != NULL) wgpuTextureViewAddRef(p->c[i].view);
		if (p->c[i].resolveTarget != NULL) wgpuTextureViewAddRef(p->c[i].resolveTarget);
	}
	if (d->depthStencilAttachment != NULL) { p->z = *d->depthStencilAttachment; wgpuTextureViewAddRef(p->z.view); }
	tape_add(TAPE_BEGIN, g_tape.pass_n++);
	return TAPE_PASS;
}

static void tape_end(WGPURenderPassEncoder p)
{
	if (p != TAPE_PASS) wgpuRenderPassEncoderEnd(p); else tape_add(TAPE_END, 0);
}
static void tape_release(WGPURenderPassEncoder p) { if (p != TAPE_PASS) wgpuRenderPassEncoderRelease(p); }
static void tape_pipe(WGPURenderPassEncoder p, WGPURenderPipeline x)
{
	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetPipeline(p, x); return; }
	wgpuRenderPipelineAddRef(x);
	tape_add(TAPE_PIPE, 0)->obj = x;
}
static void tape_ref(WGPURenderPassEncoder p, u32 r)
{
	if (p != TAPE_PASS) wgpuRenderPassEncoderSetStencilReference(p, r); else tape_add(TAPE_REF, r);
}
static void tape_group(WGPURenderPassEncoder p, u32 i, WGPUBindGroup g)
{
	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetBindGroup(p, i, g, 0, NULL); return; }
	wgpuBindGroupAddRef(g);
	tape_add(TAPE_GROUP, i)->obj = g;
}
static void tape_vbuf(WGPURenderPassEncoder p, WGPUBuffer b)     // always slot 0, the whole buffer
{
	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetVertexBuffer(p, 0, b, 0, WGPU_WHOLE_SIZE); return; }
	wgpuBufferAddRef(b);
	tape_add(TAPE_VBUF, 0)->obj = b;
}
static void tape_four(WGPURenderPassEncoder p, u32 op, u32 a, u32 b, u32 c, u32 d)
{
	if (p == TAPE_PASS) { TapeOp* o = tape_add(op, 0); o->u[0] = a; o->u[1] = b; o->u[2] = c; o->u[3] = d; }
	else if (op == TAPE_DRAW) wgpuRenderPassEncoderDraw(p, a, b, c, d);
	else wgpuRenderPassEncoderSetScissorRect(p, a, b, c, d);
}
static void tape_port(WGPURenderPassEncoder p, float x, float y, float w, float h, float a, float b)
{
	if (p != TAPE_PASS) { wgpuRenderPassEncoderSetViewport(p, x, y, w, h, a, b); return; }
	const float f[6] = { x, y, w, h, a, b };
	memcpy(tape_add(TAPE_PORT, 0)->f, f, sizeof(f));
}
static void tape_copy(WGPUCommandEncoder e, const WGPUTexelCopyTextureInfo* from, const WGPUTexelCopyTextureInfo* to, const WGPUExtent3D* size)
{
	if (e != TAPE_ENC) { wgpuCommandEncoderCopyTextureToTexture(e, from, to, size); return; }
	g_tape.copy = (TapeCopy*) tape_room(g_tape.copy, g_tape.copy_n, &g_tape.copy_cap, sizeof(*g_tape.copy));
	g_tape.copy[g_tape.copy_n] = (TapeCopy) { *from, *to, *size };
	wgpuTextureAddRef(from->texture); wgpuTextureAddRef(to->texture);
	tape_add(TAPE_COPY, g_tape.copy_n++);
}

// Plays [from, to) into e and lets go of what it held. e = NULL: only lets go.
static void tape_play(WGPUCommandEncoder e, u32 from, u32 to)
{
	WGPURenderPassEncoder p = NULL;
	for (u32 k = from; k < to; k++)
	{
		const TapeOp* o = &g_tape.op[k];
		switch (o->op)
		{
		case TAPE_BEGIN:
		{
			TapePass* s = &g_tape.pass[o->i];
			s->d.colorAttachments = s->c;
			if (s->d.depthStencilAttachment != NULL) s->d.depthStencilAttachment = &s->z;
			if (e != NULL) p = wgpuCommandEncoderBeginRenderPass(e, &s->d);
			for (size_t i = 0; i < s->d.colorAttachmentCount; i++)
			{
				if (s->c[i].view != NULL) wgpuTextureViewRelease(s->c[i].view);
				if (s->c[i].resolveTarget != NULL) wgpuTextureViewRelease(s->c[i].resolveTarget);
			}
			if (s->d.depthStencilAttachment != NULL) wgpuTextureViewRelease(s->z.view);
			break;
		}
		case TAPE_END: if (p != NULL) { wgpuRenderPassEncoderEnd(p); wgpuRenderPassEncoderRelease(p); p = NULL; } break;
		case TAPE_PIPE: if (p != NULL) wgpuRenderPassEncoderSetPipeline(p, (WGPURenderPipeline) o->obj); wgpuRenderPipelineRelease((WGPURenderPipeline) o->obj); break;
		case TAPE_REF: if (p != NULL) wgpuRenderPassEncoderSetStencilReference(p, o->i); break;
		case TAPE_GROUP: if (p != NULL) wgpuRenderPassEncoderSetBindGroup(p, o->i, (WGPUBindGroup) o->obj, 0, NULL); wgpuBindGroupRelease((WGPUBindGroup) o->obj); break;
		case TAPE_VBUF: if (p != NULL) wgpuRenderPassEncoderSetVertexBuffer(p, 0, (WGPUBuffer) o->obj, 0, WGPU_WHOLE_SIZE); wgpuBufferRelease((WGPUBuffer) o->obj); break;
		case TAPE_SCISSOR: if (p != NULL) wgpuRenderPassEncoderSetScissorRect(p, o->u[0], o->u[1], o->u[2], o->u[3]); break;
		case TAPE_PORT: if (p != NULL) wgpuRenderPassEncoderSetViewport(p, o->f[0], o->f[1], o->f[2], o->f[3], o->f[4], o->f[5]); break;
		case TAPE_DRAW: if (p != NULL) wgpuRenderPassEncoderDraw(p, o->u[0], o->u[1], o->u[2], o->u[3]); break;
		case TAPE_COPY:
		{
			const TapeCopy* c = &g_tape.copy[o->i];
			if (e != NULL) wgpuCommandEncoderCopyTextureToTexture(e, &c->from, &c->to, &c->size);
			wgpuTextureRelease(c->from.texture); wgpuTextureRelease(c->to.texture);
			break;
		}
		}
	}
}
static void tape_clear(void) { g_tape.op_n = g_tape.pass_n = g_tape.copy_n = 0; }
"""

DECL = """
// --- Layers that stay as they are (tools/patch_keep.py) ---
static void keep_buffer(WGPUBuffer buf, uint64_t offset, const void* data, size_t n);
static void keep_note_draw(u32 n, u32 instances, u32 first, u32 instance);
static void keep_note_pass(const WGPURenderPassDescriptor* d);
static void keep_note_copy(WGPUCommandEncoder e, const WGPUTexelCopyTextureInfo* from, const WGPUTexelCopyTextureInfo* to, const WGPUExtent3D* size);
""" + TAPE

BODY = r"""
// --- Layers that stay as they are (tools/patch_keep.py) ---
#define KEEP_SEGS (SIDE_MAX + 2)
#define KEEP_SPOTS 12
#define KEEP_ENTRIES 6
#define KEEP_AGE 90      // a layer is painted again after this many times left out, whatever its sum says
typedef struct { const void** key; u32* val; u32 cap, n; } KeepMap;      // pointer -> place in a list, from 1
typedef struct { u32 x, y, mip, w, h, lw, lh; uint64_t base, sum; } KeepSpot;
typedef struct { uint64_t gpu; u32 n; KeepSpot spot[KEEP_SPOTS]; } KeepUnit;   // what one layer, row or buffer holds
typedef struct { uint64_t id, gpu, seg; int set; u32 w, h, depth, units; KeepUnit* unit; } KeepTex;
typedef struct { uint64_t id, own; u32 tex, kept; } KeepView;     // id: its texture's. own: its own. kept: how many kept groups use it
typedef struct { uint64_t id; u32 kept; KeepUnit unit; } KeepBuf;
typedef struct { WGPUBuffer buf; uint64_t off, size, id; const void* sampler; u32 tex; int is_tex; } KeepEntry;
typedef struct { u32 n; int wide; WGPUBuffer first; KeepEntry e[KEEP_ENTRIES]; } KeepGroup;
enum { KEEP_DRAW, KEEP_BYTES, KEEP_TEX, KEEP_BUF };
typedef struct { int kind; u32 a, b; uint64_t c; } KeepRead;
typedef struct { uint64_t h, id; u32 from, to; int set, force; u32 op, op_end, step, step_end; } KeepSeg;

static KeepMap keep_tex_at, keep_view_at, keep_group_at, keep_buf_at;
static KeepTex* keep_tex; static KeepView* keep_view; static KeepGroup* keep_group; static KeepBuf* keep_buf;
static uint64_t keep_stamp = 1, keep_static = 0;     // keep_static: a write to a part of a buffer that has no copy
extern unsigned win_keep_painted, win_keep_left;     // win_platform.c
extern unsigned win_crash_at(void); extern void win_crash_left_out(unsigned from, unsigned to);   // win_crash.c
static struct
{
	int on, open, n, broken;                     // on: -1 = not asked yet. broken: no memory, never leave out
	WebGPURenderContext* ctx;
	KeepSeg seg[KEEP_SEGS];
	KeepRead* read; u32 read_n, read_cap;
	uint64_t drawn[SIDE_MAX], end_a[SIDE_MAX], end_src[SIDE_MAX];
	u8 valid[SIDE_MAX]; u32 age[SIDE_MAX];
	u32 off_until;                               // frame number (g_up_frame)
	u32 painted, left, forced, escapes;
	const UpBuf *xform, *color, *inv, *sizes, *cxform, *vertex;
} g_keep = { -1 };

static inline uint64_t keep_mix(uint64_t h, uint64_t v)
{
	h = (h ^ v) * 0x9E3779B97F4A7C15ull;
	return h ^ (h >> 29);
}

static uint64_t keep_sum(uint64_t h, const void* data, size_t n)
{
	const u8* p = (const u8*) data;
	h = keep_mix(h, n);
	for (; n >= 8; n -= 8, p += 8) { uint64_t v; memcpy(&v, p, 8); h = keep_mix(h, v); }
	if (n != 0) { uint64_t v = 0; memcpy(&v, p, n); h = keep_mix(h, v); }
	return h;
}

// The place of `key`, 0 = not there. add: makes a new one, *n counts them.
static u32 keep_find(KeepMap* m, const void* key, int add)
{
	if (key == NULL) return 0;
	if (add && m->n * 2 >= m->cap)
	{
		KeepMap b = { NULL, NULL, m->cap ? m->cap * 2 : 1024, m->n };
		b.key = (const void**) calloc(b.cap, sizeof(*b.key));
		b.val = (u32*) calloc(b.cap, sizeof(*b.val));
		if (b.key == NULL || b.val == NULL) { free(b.key); free(b.val); g_keep.broken = 1; return 0; }
		for (u32 i = 0; i < m->cap; i++)
		{
			if (m->key[i] == NULL) continue;
			u32 j = (u32) (keep_mix(1, (uint64_t) (uintptr_t) m->key[i]) & (b.cap - 1));
			while (b.key[j] != NULL) j = (j + 1) & (b.cap - 1);
			b.key[j] = m->key[i]; b.val[j] = m->val[i];
		}
		free(m->key); free(m->val);
		*m = b;
	}
	if (m->cap == 0) return 0;
	u32 j = (u32) (keep_mix(1, (uint64_t) (uintptr_t) key) & (m->cap - 1));
	while (m->key[j] != NULL && m->key[j] != key) j = (j + 1) & (m->cap - 1);
	if (m->key[j] == key) return m->val[j];
	if (!add) return 0;
	m->key[j] = key;
	return m->val[j] = ++m->n;
}

// Room for place `at` in a list, new places as zeros. Lists only grow: an address that comes back takes its old place.
static int keep_room(void** list, size_t one, u32 at)
{
	const u32 step = 256;
	if (at == 0) return 0;
	if (at != 1 && at % step != 0) return *list != NULL;
	const u32 have = at == 1 ? 0 : at, want = at == 1 ? step : at + step;
	void* p = realloc(*list, one * want);
	if (p == NULL) { g_keep.broken = 1; return 0; }
	memset((u8*) p + one * have, 0, one * (want - have));
	*list = p;
	return 1;
}

// The place for something just made. Places are handed out one by one, so keep_room sees each number once.
static u32 keep_make(KeepMap* m, const void* key, void** list, size_t one)
{
	const u32 before = m->n, at = keep_find(m, key, 1);
	if (at == 0 || g_keep.broken) return 0;
	if (m->n != before && !keep_room(list, one, at)) return 0;
	return at;
}

static WGPUTexture keep_new_tex(WGPUDevice dev, const WGPUTextureDescriptor* d)
{
	const WGPUTexture t = wgpuDeviceCreateTexture(dev, d);
	const u32 at = keep_make(&keep_tex_at, t, (void**) &keep_tex, sizeof(*keep_tex));
	if (at == 0) return t;
	KeepTex* k = &keep_tex[at];
	free(k->unit);
	memset(k, 0, sizeof(*k));
	k->id = ++keep_stamp;
	k->w = d->size.width; k->h = d->size.height; k->depth = d->size.depthOrArrayLayers;
	return t;
}

// --- Bind groups that are used again ---
#define GROUP_MAX 1024      // then the ones not used for GROUP_OLD frames go; all of them if that makes too little room
#define GROUP_OLD 8
#define GROUP_PARTS 5       // the filters' groups. The big ones are made once and kept by the renderer itself
typedef struct { uint64_t view, buf, off, size; const void* sampler; u32 binding, view_at, buf_at, zero; } GroupPart;
typedef struct { WGPUBindGroup g; const void* layout; uint64_t h; u32 n, used; int next; GroupPart part[GROUP_PARTS]; } GroupKept;
static struct
{
	int on, n, free, top;                        // on: -1 = not asked yet. free: first empty place, + 1. top: none is used from here on
	int head[GROUP_MAX];                         // by h: first place, + 1
	GroupKept* all;
	u32 hits, made, dropped, other;              // for BBR_KEEP_LOG. other: not of a kind that is kept
} g_group = { -1 };

static int group_on(void)
{
	if (g_group.on < 0)
	{
		g_group.on = !(getenv("BBR_GROUPS") != NULL && atoi(getenv("BBR_GROUPS")) == 0) && hand_env("BBR_SPLIT") == 0;
		if (g_group.on) g_group.all = (GroupKept*) calloc(GROUP_MAX, sizeof(*g_group.all));
		if (g_group.all == NULL) g_group.on = 0;
		for (int i = 0; g_group.on && i < GROUP_MAX; i++) g_group.all[i].next = i + 1 < GROUP_MAX ? i + 2 : 0;
		g_group.free = g_group.on;
	}
	return g_group.on;
}

static void group_drop(int i)
{
	GroupKept* k = &g_group.all[i];
	int* at = &g_group.head[k->h % GROUP_MAX];
	while (*at != i + 1) at = &g_group.all[*at - 1].next;
	*at = k->next;
	for (u32 j = 0; j < k->n; j++)
	{
		if (k->part[j].view_at != 0) keep_view[k->part[j].view_at].kept--;
		if (k->part[j].buf_at != 0) keep_buf[k->part[j].buf_at].kept--;
	}
	const WGPUBindGroup g = k->g;
	memset(k, 0, sizeof(*k));
	k->next = g_group.free; g_group.free = i + 1;
	if (--g_group.n == 0) g_group.top = 0;
	g_group.dropped++;
	rp_group_release(g);
}

// Drops the groups that hold this view, this buffer (places, 0 = none), or have this layout or sampler.
static void group_drop_with(u32 view, u32 buf, const void* other)
{
	for (int i = 0; i < g_group.top; i++)
	{
		const GroupKept* k = &g_group.all[i];
		if (k->g == NULL) continue;
		if ((view != 0 && keep_view[view].kept == 0) || (buf != 0 && keep_buf[buf].kept == 0)) return;   // that was the last one
		int hit = other != NULL && k->layout == other;
		for (u32 j = 0; j < k->n && !hit; j++)
			hit = (view != 0 && k->part[j].view_at == view) || (buf != 0 && k->part[j].buf_at == buf) || (other != NULL && k->part[j].sampler == other);
		if (hit) group_drop(i);
	}
}

static void group_make_room(void)
{
	if (g_group.free != 0) return;
	for (int i = 0; i < GROUP_MAX; i++)
		if (g_group.all[i].g != NULL && g_up_frame - g_group.all[i].used > GROUP_OLD) group_drop(i);
	if (g_group.n <= GROUP_MAX * 3 / 4) return;
	for (int i = 0; i < GROUP_MAX; i++)
		if (g_group.all[i].g != NULL) group_drop(i);
}

// What d is made of. 0 = not a kind that is kept, or something in it is not known here.
static int group_read(GroupKept* k, const WGPUBindGroupDescriptor* d)
{
	int views = 0;
	memset(k, 0, sizeof(*k));
	if (d->nextInChain != NULL || d->entryCount == 0 || d->entryCount > GROUP_PARTS) return 0;
	k->layout = d->layout; k->n = (u32) d->entryCount;
	for (u32 i = 0; i < k->n; i++)
	{
		const WGPUBindGroupEntry* s = &d->entries[i];
		GroupPart* p = &k->part[i];
		if (s->nextInChain != NULL) return 0;
		p->binding = s->binding; p->sampler = s->sampler;
		if (s->textureView != NULL)
		{
			p->view_at = keep_find(&keep_view_at, s->textureView, 0);
			if (p->view_at == 0 || keep_view[p->view_at].id == 0 || keep_view[p->view_at].own == 0) return 0;   // the window's own picture
			p->view = keep_view[p->view_at].own;
			views++;
		}
		if (s->buffer != NULL)
		{
			p->buf_at = keep_find(&keep_buf_at, s->buffer, 0);
			if (p->buf_at == 0 || keep_buf[p->buf_at].id == 0) return 0;
			p->buf = keep_buf[p->buf_at].id; p->off = s->offset; p->size = s->size;
		}
	}
	k->h = keep_sum((uint64_t) (uintptr_t) k->layout, k->part, k->n * sizeof(k->part[0]));
	return views != 0;
}

static WGPUBindGroup group_find(const GroupKept* k)
{
	for (int i = g_group.head[k->h % GROUP_MAX]; i != 0; i = g_group.all[i - 1].next)
	{
		GroupKept* c = &g_group.all[i - 1];
		if (c->h != k->h || c->layout != k->layout || c->n != k->n || memcmp(c->part, k->part, k->n * sizeof(k->part[0])) != 0) continue;
		c->used = g_up_frame;
		return c->g;
	}
	return NULL;
}

static void group_put(GroupKept* k, WGPUBindGroup g)
{
	group_make_room();
	const int i = g_group.free - 1;
	int* head = &g_group.head[k->h % GROUP_MAX];
	g_group.free = g_group.all[i].next;
	k->g = g; k->used = g_up_frame; k->next = *head;
	g_group.all[i] = *k;
	*head = i + 1;
	g_group.n++;
	if (i >= g_group.top) g_group.top = i + 1;
	for (u32 j = 0; j < k->n; j++)
	{
		if (k->part[j].view_at != 0) keep_view[k->part[j].view_at].kept++;
		if (k->part[j].buf_at != 0) keep_buf[k->part[j].buf_at].kept++;
	}
	wgpuBindGroupAddRef(g);
}

static void keep_drop_view(WGPUTextureView v)
{
	const u32 at = keep_find(&keep_view_at, v, 0);
	if (at != 0)
	{
		if (keep_view[at].kept != 0) group_drop_with(at, 0, NULL);
		keep_view[at].own = 0;
	}
	wgpuTextureViewRelease(v);
}
static void keep_drop_buf_groups(WGPUBuffer b)
{
	const u32 at = keep_find(&keep_buf_at, b, 0);
	if (at != 0 && keep_buf[at].kept != 0) group_drop_with(0, at, NULL);
}
static void keep_drop_buf(WGPUBuffer b) { keep_drop_buf_groups(b); wgpuBufferRelease(b); }
static void keep_end_buf(WGPUBuffer b) { keep_drop_buf_groups(b); wgpuBufferDestroy(b); }
static void keep_drop_layout(WGPUBindGroupLayout l) { if (l != NULL) group_drop_with(0, 0, l); wgpuBindGroupLayoutRelease(l); }
static void keep_drop_sampler(WGPUSampler x) { if (x != NULL) group_drop_with(0, 0, x); wgpuSamplerRelease(x); }

static WGPUTextureView keep_new_view(WGPUTexture t, const WGPUTextureViewDescriptor* d)
{
	const WGPUTextureView v = wgpuTextureCreateView(t, d);
	const u32 at = keep_make(&keep_view_at, v, (void**) &keep_view, sizeof(*keep_view));
	if (at == 0) return v;
	if (keep_view[at].kept != 0) group_drop_with(at, 0, NULL);   // let go of behind our back
	keep_view[at].own = ++keep_stamp;
	const u32 k = keep_find(&keep_tex_at, t, 0);
	keep_view[at].tex = k;                       // 0: made elsewhere (the window's own picture)
	keep_view[at].id = k ? keep_tex[k].id : 0;
	return v;
}

static WGPUBuffer keep_new_buf(WGPUDevice dev, const WGPUBufferDescriptor* d)
{
	const WGPUBuffer b = wgpuDeviceCreateBuffer(dev, d);
	const u32 at = keep_make(&keep_buf_at, b, (void**) &keep_buf, sizeof(*keep_buf));
	if (at == 0) return b;
	if (keep_buf[at].kept != 0) group_drop_with(0, at, NULL);
	memset(&keep_buf[at], 0, sizeof(*keep_buf));
	keep_buf[at].id = ++keep_stamp;
	return b;
}

static WGPUBindGroup keep_new_group(WGPUDevice dev, const WGPUBindGroupDescriptor* d)
{
	GroupKept made;
	const int keeps = group_on() && !g_keep.broken && group_read(&made, d);
	if (keeps)
	{
		const WGPUBindGroup old = group_find(&made);     // what keep_group says of it still holds: the same ids
		if (old != NULL) { g_group.hits++; wgpuBindGroupAddRef(old); return old; }
		g_group.made++;
	}
	else g_group.other++;
	const WGPUBindGroup g = wgpuDeviceCreateBindGroup(dev, d);
	const u32 at = keep_make(&keep_group_at, g, (void**) &keep_group, sizeof(*keep_group));
	if (at == 0) return g;
	KeepGroup* k = &keep_group[at];
	memset(k, 0, sizeof(*k));
	k->wide = d->entryCount > KEEP_ENTRIES;
	k->n = k->wide ? 0 : (u32) d->entryCount;
	k->first = d->entryCount != 0 ? d->entries[0].buffer : NULL;
	for (u32 i = 0; i < k->n; i++)
	{
		const WGPUBindGroupEntry* s = &d->entries[i];
		KeepEntry* e = &k->e[i];
		e->buf = s->buffer; e->off = s->offset; e->size = s->size;
		e->sampler = s->sampler;
		e->is_tex = s->textureView != NULL;
		const u32 v = keep_find(&keep_view_at, s->textureView, 0);
		if (v != 0) { e->tex = keep_view[v].tex; e->id = keep_view[v].id; }
	}
	if (keeps) group_put(&made, g);
	return g;
}

// One write of a picture or of bytes. The same again leaves the sum alone.
static void keep_spot(KeepUnit* u, u32 x, u32 y, u32 mip, u32 w, u32 h, uint64_t sum)
{
	for (u32 i = 0; i < u->n; i++)
	{
		KeepSpot* s = &u->spot[i];
		if (s->mip != mip) continue;
		if (s->x != x || s->y != y) { u->gpu = ++keep_stamp; u->n = 0; break; }   // they may overlap
		if (w >= s->w && h >= s->h) { s->w = w; s->h = h; s->base = s->sum = sum; }
		else   // what was there before still shows around it
		{
			if (s->lw != w || s->lh != h) s->base = s->sum;
			s->sum = keep_mix(s->base, sum);
		}
		s->lw = w; s->lh = h;
		return;
	}
	if (u->n == KEEP_SPOTS) { u->gpu = ++keep_stamp; u->n = 0; }
	u->spot[u->n++] = (KeepSpot) { x, y, mip, w, h, w, h, sum, sum };
}

static uint64_t keep_unit_sum(uint64_t h, const KeepUnit* u)
{
	h = keep_mix(h, u->gpu);
	for (u32 i = 0; i < u->n; i++)
	{
		const KeepSpot* s = &u->spot[i];
		h = keep_mix(keep_mix(h, ((uint64_t) s->x << 32 | s->y) ^ (uint64_t) s->mip << 27), (uint64_t) s->w << 32 | s->h);
		h = keep_mix(h, s->sum);
	}
	return h;
}

static int keep_units(KeepTex* k, u32 n)
{
	if (k->units >= n) return 1;
	KeepUnit* u = (KeepUnit*) realloc(k->unit, n * sizeof(*u));
	if (u == NULL) { g_keep.broken = 1; return 0; }
	memset(u + k->units, 0, (n - k->units) * sizeof(*u));
	k->unit = u; k->units = n;
	return 1;
}

// A picture sent to a texture: a layer of an array, or one whole row of the gradients, is kept apart from the others.
static void keep_picture(const WGPUTexelCopyTextureInfo* to, const void* data, size_t n, const WGPUTexelCopyBufferLayout* l, const WGPUExtent3D* e)
{
	const u32 at = keep_find(&keep_tex_at, to->texture, 0);
	if (at == 0) return;
	KeepTex* k = &keep_tex[at];
	u32 unit = 0, y = to->origin.y;
	if (k->depth > 1) unit = to->origin.z;
	else if (to->origin.x == 0 && to->mipLevel == 0 && e->height == 1 && k->h > 1 && e->width == k->w) { unit = y; y = 0; }
	if (e->depthOrArrayLayers > 1 || !keep_units(k, k->depth > 1 ? k->depth : unit != 0 ? k->h : 1) || unit >= k->units)
	{
		k->gpu = ++keep_stamp;
		return;
	}
	keep_spot(&k->unit[unit], to->origin.x, y, to->mipLevel, e->width, e->height, keep_sum(l->bytesPerRow, data, n));
}

static void keep_buffer(WGPUBuffer buf, uint64_t offset, const void* data, size_t n)
{
	if (up_find(buf) != NULL) { keep_static = keep_sum(keep_mix(keep_static, offset), data, n < 256 ? n : 256); return; }
	const u32 at = keep_find(&keep_buf_at, buf, 0);
	if (at != 0) keep_spot(&keep_buf[at].unit, (u32) offset, (u32) (offset >> 32), 0, (u32) n, 1, keep_sum(1, data, n));
}

// --- what a segment does ---
static inline KeepSeg* keep_seg(void) { return g_keep.open ? &g_keep.seg[g_keep.n] : NULL; }

static void keep_read(KeepSeg* s, int kind, u32 a, u32 b, uint64_t c)
{
	if (g_keep.read_n == g_keep.read_cap)
	{
		const u32 cap = g_keep.read_cap ? g_keep.read_cap * 2 : 1024;
		KeepRead* r = (KeepRead*) realloc(g_keep.read, cap * sizeof(*r));
		if (r == NULL) { s->force = 1; return; }
		g_keep.read = r; g_keep.read_cap = cap;
	}
	g_keep.read[g_keep.read_n++] = (KeepRead) { kind, a, b, c };
	s->to = g_keep.read_n;
}

// The stage uses what a layer left in a texture that is not its own: leaving layers out is not safe there.
static void keep_escape(void)
{
	g_keep.off_until = g_up_frame + 45;
	g_keep.escapes++;
}

static void keep_reads_tex(KeepSeg* s, u32 at, uint64_t id)
{
	KeepTex* k = at != 0 ? &keep_tex[at] : NULL;
	if (s == NULL) { if (k != NULL && k->id == id && k->seg != 0 && k->set == 0) keep_escape(); return; }
	if (k == NULL || k->id != id) { s->force = 1; return; }
	s->h = keep_mix(s->h, id);
	// Painted by this layer: follows from its commands. By another layer: left over, no layer shows another one's.
	if (k->seg != 0) return;
	s->h = keep_mix(s->h, k->gpu);
	keep_read(s, KEEP_TEX, at, 0, id);
}

static void keep_writes_tex(KeepSeg* s, u32 at, int loads)
{
	if (at == 0) { if (s != NULL) s->force = 1; return; }
	KeepTex* k = &keep_tex[at];
	if (s != NULL)
	{
		s->h = keep_mix(s->h, k->id);
		if (k->depth > 1 || (loads && k->seg != s->id)) s->force = 1;
	}
	k->seg = s != NULL ? s->id : 0;
	k->gpu = ++keep_stamp;
}

static void keep_note_draw(u32 n, u32 instances, u32 first, u32 instance)
{
	if (g_keep.on <= 0) return;
	KeepSeg* s = keep_seg();
	const int mesh = g_rp.vb != NULL;
	if (s == NULL && mesh) return;
	if (s != NULL)
	{
		s->h = keep_mix(keep_mix(s->h, (uint64_t) (uintptr_t) g_rp.pipe), (uint64_t) g_rp.ref << 32 | n);
		s->h = keep_mix(s->h, mesh ? 1 : 2);
		if (g_rp.sc_on) s->h = keep_sum(s->h, g_rp.sc, sizeof(g_rp.sc));
		if (instances != 1) s->force = 1;
	}
	for (int i = 0; i < RP_GROUPS; i++)
	{
		if (g_rp.group[i] == NULL) { if (s != NULL) s->h = keep_mix(s->h, 3); continue; }
		const u32 at = keep_find(&keep_group_at, g_rp.group[i], 0);
		if (at == 0) { if (s != NULL) s->force = 1; continue; }
		const KeepGroup* g = &keep_group[at];
		// The shared ones: keep_shape follows what a mesh reads there. The other draws have no use for them.
		if (g->first != NULL && g->first == g_keep.ctx->xform_buffer) { if (s != NULL) s->h = keep_mix(s->h, 4); continue; }
		if (g->wide)
		{
			if (s != NULL) { s->h = keep_mix(s->h, 5); if (g_rp.group[i] != g_keep.ctx->fragment_sampler_bg) s->force = 1; }
			continue;
		}
		for (u32 j = 0; j < g->n; j++)
		{
			const KeepEntry* e = &g->e[j];
			if (e->is_tex) { keep_reads_tex(s, e->tex, e->id); continue; }
			if (s == NULL) continue;
			if (e->buf == NULL) { s->h = keep_mix(s->h, (uint64_t) (uintptr_t) e->sampler); continue; }
			if (e->size == 0 || e->size > 256) { s->force = 1; continue; }
			if (up_find(e->buf) != NULL) { keep_read(s, KEEP_BYTES, (u32) e->off, (u32) e->size, (uint64_t) (uintptr_t) e->buf); continue; }
			const u32 b = keep_find(&keep_buf_at, e->buf, 0);
			if (b == 0) s->force = 1;
			else keep_read(s, KEEP_BUF, b, 0, keep_buf[b].id);
		}
	}
	if (s != NULL && mesh) keep_read(s, KEEP_DRAW, first + g_rp.vb_first, n, instance);
	else if (s != NULL) s->h = keep_mix(s->h, (uint64_t) first << 32 | instance);
}

static void keep_note_pass(const WGPURenderPassDescriptor* d)
{
	if (g_keep.on <= 0) return;
	KeepSeg* s = keep_seg();
	for (size_t i = 0; i < d->colorAttachmentCount; i++)
	{
		const WGPURenderPassColorAttachment* c = &d->colorAttachments[i];
		if (s != NULL)
		{
			s->h = keep_mix(keep_mix(s->h, 6), (uint64_t) c->loadOp << 32 | c->storeOp);
			s->h = keep_sum(s->h, &c->clearValue, sizeof(c->clearValue));
		}
		const u32 v = keep_find(&keep_view_at, c->view, 0), r = keep_find(&keep_view_at, c->resolveTarget, 0);
		keep_writes_tex(s, v ? keep_view[v].tex : 0, c->loadOp != WGPULoadOp_Clear);
		if (c->resolveTarget != NULL) keep_writes_tex(s, r ? keep_view[r].tex : 0, 0);
	}
	const WGPURenderPassDepthStencilAttachment* z = d->depthStencilAttachment;
	if (z == NULL) return;
	if (s != NULL)
	{
		s->h = keep_mix(keep_mix(s->h, 7), (uint64_t) z->stencilLoadOp << 32 | z->stencilStoreOp);
		s->h = keep_mix(keep_mix(s->h, (uint64_t) z->depthLoadOp << 32 | z->depthStoreOp), z->stencilClearValue);
		s->h = keep_sum(s->h, &z->depthClearValue, sizeof(z->depthClearValue));
	}
	const u32 v = keep_find(&keep_view_at, z->view, 0);
	keep_writes_tex(s, v ? keep_view[v].tex : 0, z->stencilLoadOp == WGPULoadOp_Load || z->depthLoadOp == WGPULoadOp_Load);
}

static void keep_note_copy(WGPUCommandEncoder e, const WGPUTexelCopyTextureInfo* from, const WGPUTexelCopyTextureInfo* to, const WGPUExtent3D* size)
{
	if (g_keep.on < 0) return;
	KeepSeg* s = g_keep.open && e == g_side.enc ? keep_seg() : NULL;
	const u32 a = keep_find(&keep_tex_at, from->texture, 0), b = keep_find(&keep_tex_at, to->texture, 0);
	if (s != NULL)
	{
		const u32 v[11] = { from->mipLevel, from->origin.x, from->origin.y, from->origin.z, to->mipLevel, to->origin.x, to->origin.y,
		                    to->origin.z, size->width, size->height, size->depthOrArrayLayers };
		s->h = keep_sum(s->h, v, sizeof(v));
	}
	keep_reads_tex(s, a, a ? keep_tex[a].id : 0);
	if (s == NULL && b != 0 && keep_tex[b].depth > 1 && size->depthOrArrayLayers == 1 && keep_units(&keep_tex[b], keep_tex[b].depth)
	    && to->origin.z < keep_tex[b].units)
	{
		keep_tex[b].unit[to->origin.z].gpu = ++keep_stamp;   // one picture of a pool
		return;
	}
	keep_writes_tex(s, b, 0);
}

static void keep_note_port(float x, float y, float w, float h, float a, float b)
{
	const float v[6] = { x, y, w, h, a, b };
	KeepSeg* s = keep_seg();
	if (s != NULL) s->h = keep_sum(s->h, v, sizeof(v));
}

// --- begin and end of a segment, from side_park, side_layer and side_back ---
static int keep_can_open(void)
{
	if (g_keep.on < 0) g_keep.on = !(getenv("BBR_KEEP") != NULL && atoi(getenv("BBR_KEEP")) == 0) && hand_env("BBR_SPLIT") == 0;
	return !g_keep.on || g_keep.n < KEEP_SEGS;
}

static void keep_open(WebGPURenderContext* ctx)
{
	if (!g_keep.on) return;
	g_keep.ctx = ctx;
	g_keep.seg[g_keep.n] = (KeepSeg) { 1, ++keep_stamp, g_keep.read_n, g_keep.read_n, -1, 0, g_tape.op_n, g_tape.op_n, win_crash_at(), 0 };
	g_keep.open = 1;
}

static uint64_t keep_age(WGPUTexture t)
{
	const u32 at = keep_find(&keep_tex_at, t, 0);
	return at != 0 ? keep_mix(keep_tex[at].id, keep_tex[at].gpu) : 0;
}

static void keep_layer(int k)
{
	KeepSeg* s = keep_seg();
	if (s == NULL) return;
	const u32 a = keep_find(&keep_tex_at, g_side.set[k].a, 0), b = keep_find(&keep_tex_at, g_side.set[k].src, 0);
	s->set = k;
	if (a == 0 || b == 0) { s->force = 1; return; }
	keep_tex[a].set = keep_tex[b].set = k + 1;
	// Someone else painted into them since.
	if (keep_age(g_side.set[k].a) != g_keep.end_a[k] || keep_age(g_side.set[k].src) != g_keep.end_src[k]) s->force = 1;
}

static void keep_close(void)
{
	KeepSeg* s = keep_seg();
	if (s == NULL) return;
	s->op_end = g_tape.op_n;
	g_side.enc = NULL;
	if (s->set >= 0)
	{
		g_keep.end_a[s->set] = keep_age(g_side.set[s->set].a);
		g_keep.end_src[s->set] = keep_age(g_side.set[s->set].src);
	}
	s->step_end = win_crash_at();
	g_keep.open = 0;
	g_keep.n++;
}

// --- the sum of the data, when the frame is sent. 0 = something is not known ---
static int keep_row(uint64_t* h, const UpBuf* u, size_t at, size_t n)
{
	if (u == NULL) return 0;
	if (at < u->from) { *h = keep_mix(*h, at + 1); return 1; }     // never changes, or keep_static does
	at -= u->from;
	if (at + n > u->size) return 0;
	uint64_t any = 0, v;
	for (size_t i = 0; i + 8 <= n; i += 8) { memcpy(&v, u->now + at + i, 8); any |= v; }
	if (any == 0) *h = keep_mix(*h, at + 1);     // perhaps never written through the copy: which one it is counts
	*h = keep_sum(*h, u->now + at, n);
	return 1;
}

static const u32* keep_vertices(const WebGPURenderContext* ctx, size_t at, size_t n)
{
	const size_t base = ctx->dynamic_vertex_base;
	if (at + n <= base && at < base) return ctx->shape_data != NULL ? (const u32*) (const void*) ctx->shape_data + at * 4 : NULL;
	const UpBuf* u = g_keep.vertex;
	if (at < base || u == NULL || u->from != base * 16 || (at - base + n) * 16 > u->size) return NULL;
	return (const u32*) (const void*) (u->now + (at - base) * 16);
}

static uint64_t keep_layer_sum(uint64_t h, WGPUTexture t, u32 unit)
{
	const u32 at = keep_find(&keep_tex_at, t, 0);
	if (at == 0) return keep_mix(h, 8);
	const KeepTex* k = &keep_tex[at];
	h = keep_mix(keep_mix(h, k->id), k->gpu);
	return unit < k->units ? keep_unit_sum(h, &k->unit[unit]) : h;
}

static int keep_paint(const WebGPURenderContext* ctx, uint64_t* h, u32 type, u32 y)
{
	if (type == 0) return keep_row(h, g_keep.color, (size_t) (y & 0xFFFFu) * 16, 16);
	if ((type & 0xF0u) == 0x10u)
	{
		if (!keep_row(h, g_keep.inv, (size_t) (y & 0xFFFFu) * 64, 64)) return 0;
		*h = keep_layer_sum(keep_mix(*h, y >> 16), ctx->gradient_tex, y & 0xFFFFu);
		return 1;
	}
	if ((type & 0xF0u) == 0x40u)
	{
		const size_t slot = (size_t) (y & 0xFFFFu) * 32;
		if (!keep_row(h, g_keep.inv, (size_t) (y >> 16) * 64, 64) || !keep_row(h, g_keep.sizes, slot, 32)) return 0;
		if (slot < g_keep.sizes->from) return 0;
		u32 to[8];
		memcpy(to, g_keep.sizes->now + slot - g_keep.sizes->from, 32);
		const u32 pool = to[4] & 0xFFu;
		if (pool >= BITMAP_POOL_COUNT) return 0;
		*h = keep_layer_sum(*h, ctx->bitmap_pools[pool].tex, to[5] & 0xFFFFu);
		return 1;
	}
	*h = keep_mix(*h, y);     // the colour itself
	return 1;
}

// The mesh itself and what its colours, bands and pictures read. 0 = something is not known.
static uint64_t keep_mesh_sum(const WebGPURenderContext* ctx, u32 first, u32 n)
{
	uint64_t h = 1;
	const u32* v = keep_vertices(ctx, first, n);
	if (v == NULL) return 0;
	u32 last_type = ~0u, last_y = 0, head = ~0u;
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
		if (!keep_paint(ctx, &h, type, y)) return 0;
	}
	return h != 0 ? h : 1;
}

// A glow draws the same mesh several times a frame. All the sums of one keep_take see the same data (nothing is
// written while it runs), so a mesh is summed up once there.
#define MESH_SUMS 1024
static struct { u32 first, n, take; uint64_t sum; } mesh_sum[MESH_SUMS];
static u32 mesh_take = 0, mesh_again = 0;
static int mesh_on = -1;

static int keep_shape(const WebGPURenderContext* ctx, uint64_t* out, u32 first, u32 n, u32 instance)
{
	uint64_t h = *out, sum;
	if (!keep_row(&h, g_keep.xform, (size_t) (instance & 0xFFFFu) * 64, 64)
	    || !keep_row(&h, g_keep.cxform, (size_t) (instance >> 16) * 80, 80)) return 0;
	__typeof__(mesh_sum[0])* m = &mesh_sum[keep_mix(n, first) % MESH_SUMS];
	if (mesh_on && m->take == mesh_take && m->first == first && m->n == n) { sum = m->sum; mesh_again++; }
	else
	{
		sum = keep_mesh_sum(ctx, first, n);
		m->first = first; m->n = n; m->take = mesh_take; m->sum = sum;
	}
	if (sum == 0) return 0;
	*out = keep_mix(h, sum);
	return 1;
}

static uint64_t keep_seg_sum(const WebGPURenderContext* ctx, const KeepSeg* s)
{
	uint64_t h = keep_mix(s->h, keep_static);
	for (u32 i = s->from; i < s->to; i++)
	{
		const KeepRead* r = &g_keep.read[i];
		h = keep_mix(h, (uint64_t) r->kind + 16);
		if (r->kind == KEEP_DRAW) { if (!keep_shape(ctx, &h, r->a, r->b, (u32) r->c)) return 0; }
		else if (r->kind == KEEP_BYTES)
		{
			const UpBuf* u = up_find((WGPUBuffer) (uintptr_t) r->c);
			if (u == NULL || r->a < u->from || r->a - u->from + r->b > u->size) return 0;
			h = keep_sum(h, u->now + (r->a - u->from), r->b);
		}
		else if (r->kind == KEEP_TEX)
		{
			const KeepTex* k = &keep_tex[r->a];
			if (k->id != r->c) return 0;
			for (u32 j = 0; j < k->units; j++) h = keep_unit_sum(h, &k->unit[j]);
		}
		else
		{
			if (keep_buf[r->a].id != r->c) return 0;
			h = keep_unit_sum(keep_mix(h, r->c), &keep_buf[r->a].unit);
		}
	}
	return h != 0 ? h : 1;
}

// BBR_KEEP_LOG=2: what made a layer be painted again, at most 400 lines.
static void keep_why(const WebGPURenderContext* ctx, const KeepSeg* s, uint64_t h)
{
	static struct { uint64_t base, fixed; u32 n; uint64_t* one; } was[SIDE_MAX];
	static int lines = 0;
	const int k = s->set;
	if (lines >= 400) return;
	if (k < 0 || h == 0) { lines++; fprintf(stderr, "[keep] picture %u, layer %d: never kept (forced %d, %u commands)\n", g_up_frame, k, s->force, s->op_end - s->op); return; }
	const u32 n = s->to - s->from;
	uint64_t* now = (uint64_t*) malloc((n + 1) * sizeof(*now));
	if (now == NULL) return;
	KeepSeg t = *s;
	t.h = 1;
	u32 diff = 0, first = 0;
	for (u32 i = 0; i < n; i++)
	{
		t.from = s->from + i; t.to = t.from + 1;
		now[i] = keep_static == was[k].fixed || was[k].one == NULL ? keep_seg_sum(ctx, &t) : 0;
		if (was[k].one != NULL && i < was[k].n && now[i] != 0 && now[i] != was[k].one[i] && diff++ == 0) first = i;
	}
	if (was[k].one != NULL && g_keep.age[k] < KEEP_AGE)
	{
		const KeepRead* r = n != 0 ? &g_keep.read[s->from + first] : NULL;
		lines++;
		fprintf(stderr, "[keep] picture %u, layer %d, %u commands: %s%s reads %u then %u, %u differ, first %u: kind %d at %u, %u long, age %u\n", g_up_frame, k, s->op_end - s->op,
		        was[k].base != s->h ? "commands differ," : "", was[k].fixed != keep_static ? " unseen buffer written," : "", was[k].n, n, diff, first,
		        r ? r->kind : -1, r ? r->a : 0, r ? r->b : 0, g_keep.age[k]);
	}
	free(was[k].one);
	was[k].one = now; was[k].n = n; was[k].base = s->h; was[k].fixed = keep_static;
}

// Puts one command list with the layers that have to run, in order, into `out`. After up_flush, before the stage's own.
static size_t keep_take(WebGPURenderContext* ctx, WGPUCommandBuffer* out, size_t n)
{
	if (g_keep.on <= 0) return n;
	if (g_keep.open) { keep_seg()->force = 1; keep_close(); }
	WGPUCommandEncoder enc = NULL;
	g_keep.xform = up_find(ctx->xform_buffer); g_keep.color = up_find(ctx->color_buffer);
	g_keep.inv = up_find(ctx->inv_mat_buffer); g_keep.sizes = up_find(ctx->bitmap_sizes_buffer);
	g_keep.cxform = up_find(ctx->cxform_buffer); g_keep.vertex = up_find(ctx->vertex_buffer);
	if (mesh_on < 0) mesh_on = !(getenv("BBR_SUMS") != NULL && atoi(getenv("BBR_SUMS")) == 0);
	if (++mesh_take == 0) { memset(mesh_sum, 0, sizeof(mesh_sum)); mesh_take = 1; }
	for (int i = 0; i < g_keep.n; i++)
	{
		KeepSeg* s = &g_keep.seg[i];
		const int k = s->set;
		const uint64_t h = k >= 0 && !s->force && !g_keep.broken ? keep_seg_sum(ctx, s) : 0;
		if (h != 0 && g_keep.valid[k] && g_keep.drawn[k] == h && g_up_frame >= g_keep.off_until
		    && ++g_keep.age[k] < KEEP_AGE + (u32) k * 3)
		{
			tape_play(NULL, s->op, s->op_end);
			g_keep.left++;
			win_keep_left++;
			win_crash_left_out(s->step, s->step_end);
		}
		else
		{
			if (hand_env("BBR_KEEP_LOG") > 1) keep_why(ctx, s, h);
			if (enc == NULL) enc = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);
			tape_play(enc, s->op, s->op_end);
			g_keep.painted++;
			win_keep_painted++;
			if (h == 0) g_keep.forced++;
			if (k >= 0) { g_keep.drawn[k] = h; g_keep.valid[k] = h != 0; g_keep.age[k] = 0; }
		}
	}
	if (enc != NULL) { out[n++] = wgpuCommandEncoderFinish(enc, NULL); wgpuCommandEncoderRelease(enc); }
	tape_clear();
	g_keep.n = 0;
	g_keep.read_n = 0;
	static int log = -1; static u32 frames = 0;
	if (log < 0) log = hand_env("BBR_KEEP_LOG");
	if (log > 0 && ++frames % 90 == 0)
	{
		fprintf(stderr, "keep: %u layers painted (%u not understood), %u left out, %u escapes\n",
		        g_keep.painted, g_keep.forced, g_keep.left, g_keep.escapes);
		fprintf(stderr, "keep: bind groups %u used again, %u made, %u dropped, %u of another kind, %d kept; %u meshes not summed again\n",
		        g_group.hits, g_group.made, g_group.dropped, g_group.other, g_group.n, mesh_again);
		g_keep.painted = g_keep.forced = g_keep.left = g_keep.escapes = 0;
		g_group.hits = g_group.made = g_group.dropped = g_group.other = mesh_again = 0;
	}
	return n;
}

#define wgpuDeviceCreateTexture(d, x) keep_new_tex(d, x)
#define wgpuTextureCreateView(t, x) keep_new_view(t, x)
#define wgpuDeviceCreateBuffer(d, x) keep_new_buf(d, x)
#undef wgpuDeviceCreateBindGroup
#define wgpuDeviceCreateBindGroup(d, x) keep_new_group(d, x)
#undef wgpuQueueWriteTexture
#define wgpuQueueWriteTexture(q, t, p, n, l, e) \
	do { keep_picture(t, p, n, l, e); (wgpuQueueWriteTexture)(q, t, p, n, l, e); } while (0)
#define wgpuRenderPassEncoderSetViewport(p, x, y, w, h, a, b) \
	do { keep_note_port(x, y, w, h, a, b); tape_port(p, x, y, w, h, a, b); } while (0)
#define wgpuRenderPassEncoderRelease(p) tape_release(p)
#define wgpuBufferRelease(b) keep_drop_buf(b)
#define wgpuBufferDestroy(b) keep_end_buf(b)
#define wgpuBindGroupLayoutRelease(l) keep_drop_layout(l)
#define wgpuSamplerRelease(x) keep_drop_sampler(x)
"""

STEPS = [
    ("static void bbr_spread_frame(void);\n", "static void bbr_spread_frame(void);\n" + DECL),
    # the places where commands leave for the graphics library
    ("\twgpuRenderPassEncoderDraw(g_rp.pass, n, 1, g_rp.first, g_rp.instance);\n", "\ttape_four(g_rp.pass, TAPE_DRAW, n, 1, g_rp.first, g_rp.instance);\n"),
    ("\telse wgpuRenderPassEncoderDraw(p, n, instances, first, instance);\n", "\telse tape_four(p, TAPE_DRAW, n, instances, first, instance);\n"),
    ("\t\tif (g_rp.pipe != g_rp.pipe_set) wgpuRenderPassEncoderSetPipeline(p, g_rp.pipe);\n", "\t\tif (g_rp.pipe != g_rp.pipe_set) tape_pipe(p, g_rp.pipe);\n"),
    ("\t\tif (g_rp.ref != g_rp.ref_set) wgpuRenderPassEncoderSetStencilReference(p, g_rp.ref);\n", "\t\tif (g_rp.ref != g_rp.ref_set) tape_ref(p, g_rp.ref);\n"),
    ("\t\t\t\twgpuRenderPassEncoderSetBindGroup(p, i, g_rp.group[i], 0, NULL);\n", "\t\t\t\ttape_group(p, i, g_rp.group[i]);\n"),
    ("\t\t\twgpuRenderPassEncoderSetVertexBuffer(p, 0, g_rp.vb, 0, WGPU_WHOLE_SIZE);\n", "\t\t\ttape_vbuf(p, g_rp.vb);\n"),
    ("\trp_send();\n\twgpuRenderPassEncoderSetScissorRect(p, x, y, w, h);\n#if SCN\n", "\trp_send();\n\ttape_four(p, TAPE_SCISSOR, x, y, w, h);\n#if SCN\n"),
    ("\trp_send();\n\twgpuRenderPassEncoderSetScissorRect(p, x, y, w, h);\n}\n", "\trp_send();\n\ttape_four(p, TAPE_SCISSOR, x, y, w, h);\n}\n"),
    ("\tmemset(&g_rp, 0, sizeof(g_rp));\n\twgpuRenderPassEncoderEnd(p);\n", "\tmemset(&g_rp, 0, sizeof(g_rp));\n\ttape_end(p);\n"),
    ("\treturn wgpuCommandEncoderBeginRenderPass(e, d);\n", "\treturn tape_begin(e, d);\n"),
    ("\tif (g_side.enc == NULL) g_side.enc = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);\n",
     "\tif (g_side.enc == NULL) g_side.enc = g_keep.on > 0 ? TAPE_ENC : wgpuDeviceCreateCommandEncoder(ctx->device, NULL);\n"),
    ("\t{\n\t\twgpuQueueWriteBuffer(queue, buf, offset, data, n);\n\t\treturn;\n",
     "\t{\n\t\tkeep_buffer(buf, offset, data, n);\n\t\twgpuQueueWriteBuffer(queue, buf, offset, data, n);\n\t\treturn;\n"),
    ("\trp_on(p);\n\tmark_note_draw(g_rp.pipe);\n",
     "\trp_on(p);\n\tkeep_note_draw(n, instances, first, instance);\n\tmark_note_draw(g_rp.pipe);\n"),
    ("\twin_recover_pass(d->label.data);\n", "\tkeep_note_pass(d);\n"),
    ("\twgpuCommandEncoderCopyTextureToTexture(e, from, to, size);\n",
     "\tkeep_note_copy(e, from, to, size);\n\ttape_copy(e, from, to, size);\n"),
    ("#define wgpuBindGroupRelease(g) rp_group_release(g)\n",
     "#define wgpuBindGroupRelease(g) rp_group_release(g)\n" + BODY),
    # a view that goes takes its bind groups along (this name is already taken by patch_win.py)
    ("#define wgpuTextureViewRelease(...) (win_dred_check(), wgpuTextureViewRelease(__VA_ARGS__))\n",
     "#define wgpuTextureViewRelease(...) (win_dred_check(), keep_drop_view(__VA_ARGS__))\n"),
    # a segment for each time the stage is parked
    ("\t    || g_pass_view != NULL || g_nested_filter_level >= 0 || turned_layer_open()) return 0;\n\trp_on(ctx->render_pass);\n",
     "\t    || g_pass_view != NULL || g_nested_filter_level >= 0 || turned_layer_open() || !keep_can_open()) return 0;\n"
     "\trp_on(ctx->render_pass);\n"),
    ("\tg_side.parked = g_side.fresh = 1;\n", "\tg_side.parked = g_side.fresh = 1;\n\tkeep_open(ctx);\n"),
    ("\tctx->filter_src_tex = g_side.set[k].src; ctx->filter_src_view = g_side.set[k].vsrc;\n}\n",
     "\tctx->filter_src_tex = g_side.set[k].src; ctx->filter_src_view = g_side.set[k].vsrc;\n\tkeep_layer(k);\n}\n"),
    ("\tctx->encoder = g_side.main;\n", "\tctx->encoder = g_side.main;\n\tkeep_close();\n"),
    # sending them, at the end of a frame and where a heavy one is cut
    ("\tWGPUCommandBuffer cmds[2]; size_t cmd_n = 0;\n",
     "\tWGPUCommandBuffer cmds[KEEP_SEGS + 2]; size_t cmd_n = keep_take(ctx, cmds, 0);\n"),
    ("\tif (cmd_n == 2) wgpuCommandBufferRelease(cmds[0]);\n",
     "\tfor (size_t i = 0; i + 1 < cmd_n; i++) wgpuCommandBufferRelease(cmds[i]);\n"),
    ("\tWGPUCommandBuffer sent[2]; size_t sent_n = 0;\n",
     "\tWGPUCommandBuffer sent[KEEP_SEGS + 2]; size_t sent_n = keep_take(ctx, sent, 0);\n"),
]


def apply(text):
    for old, new in STEPS[1:] + STEPS[:1]:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
