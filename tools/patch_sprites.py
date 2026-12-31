"""BBR_SPRITES: artwork kept as sprites (0 = as before).

What is drawn is painted once by the processor, from the same scan as hqs_*, into a page of a pool made at the start:
premultiplied, with its smooth edges. After that it is one box a picture, wherever it moves, turns or fades.
- In the same place (or whole pixels away) it is copied 1:1. Moved by part of a pixel, turned or scaled: linear.
- Painted again when it is more than 8 % larger than painted (or under 72 %), and once more when it has come to rest.
- Larger than a page (walls, stands, ground): in tiles of 504 px, each painted once when it first shows (spr_tiles). At rest
  what shows is painted as one. Faded with paints over each other: one box a paint.
- Text and drawings of the drawing API: a sprite for each content and place, from the third picture on.
- Shapes that stand still beside each other for four pictures are one sprite (they wait in g_spr.wait until
  something else is drawn or changed: spr_sync). As soon as one of them moves they are drawn one by one again.
- sprites.bin beside the save data holds what was painted, with its pixels; the next start reads it. A thread writes it.
  Another game, version or a damaged record: painted again. At most 190 MB. BBR_SPRITES_FILE=0: no file.
- Nothing waits for a picture: a thread (spr_worker) opens the file, reads from it and fills in what is painted; the game
  only finds the outlines (spr_work_scan, SPR_TIME a picture) and hands finished pictures to the chip (spr_take). Until
  one is there, the nearest one of another size stands in, scaled smoothly, for SPR_SOON pictures after a new size. A
  shape in tiles changes over when all tiles that show are there: tiles of two sizes are never mixed.
- The old way stays for: morphs, blends, turned layers, masks that are not boxes, bitmap fills, alpha added by a
  colour transform, plain rectangles.
BBR_SPRITES_LOG=1: one line a second ("longest": the most ms one picture spent on all this). Pool: 102 MB, with BBR_LOWMEM=1 34 MB.
"""
import hashlib, pathlib, re

DECL = """#if MSAA_SAMPLES != 1 && HIGH_SCAN
static void spr_create(WebGPURenderContext* ctx, WGPURenderPipelineDescriptor rp, const WGPUDepthStencilState* masked);   // patch_sprites.py
static int spr_only_on = 0, spr_only[4];   // a scan for tiles: only these sub-pixels are asked for (hqs_begin)
static void spr_note_cxform(u32 slot, const float* cx);
static void spr_close(void);
static int spr_kept(WebGPURenderContext* ctx, const uint64_t h[2], const double kd[7], u32 transform_id, u32 cxform_id, int text);
static void spr_sync(WebGPURenderContext* ctx);
#define SPR_SYNC(ctx) spr_sync(ctx)
#else
#define SPR_SYNC(ctx) ((void) 0)
#endif
"""

CODE = r'''#if MSAA_SAMPLES != 1 && HIGH_SCAN
// --- Sprites (tools/patch_sprites.py) ---
#define SPR_PAGE 2048
#define SPR_HIGH 2176                  // two full 1920 x 1080 pictures; 17 MB a page
#define SPR_PAGES 6
#define SPR_ROWS (SPR_HIGH / 16)
#define SPR_SHAPES 16384               // powers of two
#define SPR_LINKS 16384
#define SPR_KNOWN 32768
#define SPR_ITEMS 8192
#define SPR_WAIT 1024                  // shapes waiting to be drawn
#define SPR_SET 512                    // shapes in one sprite
#define SPR_PARTS 8
#define SPR_TIME 6000000ull            // ns a picture may spend on painting and loading; what has begun is finished
#define SPR_PX_NS 40.0                 // ns to paint one px, about: small ones are painted at once, others by spr_worker
#define SPR_SMALL 150000               // px: a saved one this small is read at once
#define SPR_SOON 240                   // pictures after a new size in which one of any other size may stand in
#define SPR_PENDS 64                   // pictures asked of spr_worker at a time
#define SPR_GROWN 1.08                 // this much larger than painted still looks sharp
#define SPR_SHRUNK 0.72
#define SPR_FILE_MAX (190ll << 20)
#define SPR_VERSION 2u                 // of the file: another one whenever the painting changes
typedef struct { int h, x; u32 used; } SprShelf;   // h = 0: no shelf begins here. x: how much of it is taken
// part: -1 = all of the shape, else the paints that lie side by side. cut: sides where it was cut off at the stage.
typedef struct { int shape, next, page, x, y, w, h, x0, y0, phase[2], part, cut; double k[6]; } SprItem;   // shape = -1: free
typedef struct
{
	uint64_t a, b;   // a shape: where its vertices are, how many. A set or a drawing: a hash
	int set, first, bad, plain, known, over, parts, bounds, fast, linked;   // linked: its links and members are in the file
	u32 held, seen, seen_at, painted, wait;
	float box[4];
	struct { double k[6]; u32 at, still; } was[4];
	double tiled[2], org[2];   // the scale it was last drawn at in tiles, and where
	u32 tiled_at;
} SprShape;
typedef struct
{
	SprShape* sh; size_t offset, n; u32 transform_id, cxform_id; float times;
	double kd[7], scale, box[4]; int frame[2], phase[2];
} SprEl;
typedef struct { uint64_t key, id; double r[6]; u32 at, still; int set; } SprLink;
typedef struct
{
	u32 magic, kind;   // 1 = a sprite, 2 = links
	uint64_t sum, a, b;
	double k[8];       // the affine, its scale, the scale of strokes
	int part, parts, over, x0, y0, phase[2], cut, w, h, stage[2];
	u32 bytes, check, spare, head;
} SprRec;
typedef struct { SprRec r; Sint64 at; int next; } SprSaved;
// A finished picture. made: 1 painted, 0 read, -1 it failed, -2 it can never be painted
typedef struct SprJob { struct SprJob* next; SprRec r; int saved, made; u32 px[]; } SprJob;
// A picture to be painted: all that spr_fill needs, so that nothing the game changes meanwhile is read.
typedef struct { int y0, rows, solid, breaks, who, ok; size_t at, ramp; u32 sx; float A, c[3], m[16]; double f; } SprPart;
typedef struct { SprRec rec; int clip[4], clipped, tile, none, x0, y0, w, W, H; } SprPiece;
typedef struct SprWork
{
	struct SprWork* next;
	int saved;                       // from 0: no painting, this one is to be read
	SprShape* sh; uint64_t a, b;
	SprEl* el; int n, at;            // what is scanned, and how far
	double grow, stage_o[2], (*k)[6];
	SprPart* part; size_t part_cap; u32 m;
	HqsRow* row; size_t row_n, row_cap;
	HqsSub* sub; size_t sub_n, sub_cap;
	u8* ramp; size_t ramp_n, ramp_cap;
	int box[4];                      // sub-pixels
	SprPiece* piece; int pieces;
} SprWork;
enum { SPR_DYNAMIC, SPR_LAYER, SPR_MASK, SPR_BLEND, SPR_COLOUR, SPR_KIND, SPR_BIG, SPR_NEW, SPR_FAST, SPR_FULL, SPR_WHY };
static struct
{
	int on, log, pages, bake;   // bake: BBR_PAINT, see spr_bake
	int none, lost;   // works that have no picture at this size (too large for a page, or all outside the clip); pictures the file did not take
	WGPURenderPipeline pipe[2];   // [1]: inside a mask
	WGPUTexture tex[SPR_PAGES];
	WGPUBindGroup bg[SPR_PAGES];
	SprShelf shelf[SPR_PAGES][SPR_ROWS];
	SprItem* item; SprShape* shape; SprLink* link; uint64_t* known; u32 known_n;
	SprEl* wait; int wait_n, busy;
	const void* data; size_t data_size;   // all of it goes when it changes
	u32 clock; int orders, item_at; Uint64 ns, longest;   // of this picture: works begun, time spent
	u32 painted, loaded, drawn, whole, inside, tiles, stood, old[SPR_WHY]; Uint64 said;
	// The file
	int file, quit, stage[2], size[2]; u32 size_at;   // file: 0 not opened yet, 1 open, -1 none, 2 being opened. stage: read ahead for it; size: now
	uint64_t sum, list_sum;
	SDL_IOStream* io; SDL_Mutex* lock; SDL_Condition* more; SDL_Thread* thread;
	SDL_Mutex* disk;   // for io and end
	SprSaved* saved; int saved_n; size_t saved_cap; int heads[4096];
	SprJob *job, **job_end; size_t job_bytes; Sint64 end;
	// spr_worker. With the lock: work ([0]: to be read), out, ahead, stop
	SDL_Thread* worker; SDL_Condition* todo; SDL_AtomicInt opened; int stop, fill;
	char path[1024]; uint64_t* ids; size_t ids_n, ids_cap;   // links found in the file
	SprWork* work[2]; SprJob *out, **out_end; size_t out_bytes;
	int *ahead, ahead_n, ahead_at;
	SprWork* half;   // a set whose shapes are not all scanned yet
	struct { uint64_t a, b; int part; double px; } pend[SPR_PENDS + 16]; int pend_n;
} g_spr = { -1 };
static void spr_drop(void);
static int spr_soon(void) { return hqs_clock - g_spr.size_at < SPR_SOON; }
static float (*spr_cx)[20] = NULL; static size_t spr_cx_cap = 0;   // per cxform slot

static void spr_note_cxform(u32 slot, const float* cx)
{
	const size_t had = spr_cx_cap;
	float (*p)[20] = hqs_grow(spr_cx, &spr_cx_cap, (size_t) slot + 1, sizeof(*spr_cx));
	if (p == NULL) return;
	for (size_t i = had; i < spr_cx_cap; i++) p[i][0] = NAN;
	spr_cx = p;
	memcpy(p[slot], cx, sizeof(*p));
}

static const float* spr_cxform(const WebGPURenderContext* ctx, u32 id)
{
	if (id < spr_cx_cap && !isnan(spr_cx[id][0])) return spr_cx[id];
	if (ctx->cxform_data != NULL && ((size_t) id + 1) * 80 <= ctx->cxform_data_size) return (const float*) ctx->cxform_data + (size_t) id * 20;
	return NULL;
}

static uint64_t spr_mix(uint64_t h, const void* data, size_t n)
{
	const u8* p = (const u8*) data;
	for (; n != 0; )
	{
		uint64_t w = 0;
		const size_t k = n < 8 ? n : 8;
		memcpy(&w, p, k);
		h = (h ^ w) * 0x9E3779B97F4A7C15ull;
		h ^= h >> 29;
		p += k; n -= k;
	}
	return h;
}

static const char* spr_wgsl =
"@group(0) @binding(0) var<storage, read> transforms: array<mat4x4f>;\n"
"@group(0) @binding(4) var<storage, read> cxforms: array<vec4f>;\n"
"struct Stage { matrix: mat4x4f };\n"
"@group(1) @binding(0) var<uniform> stage: Stage;\n"
"@group(2) @binding(0) var tex: texture_2d<f32>;\n"
"@group(2) @binding(1) var samp: sampler;\n"
HQM_WGSL("3")
"struct Out { @builtin(position) position: vec4f, @location(0) uv: vec2f, @location(1) @interpolate(flat) cx: u32 };\n"
"@vertex\n"
"fn vs_main(@location(0) p: vec2f, @location(1) s: vec2u, @builtin(instance_index) id: u32) -> Out {\n"
"  var out: Out;\n"
"  out.position = stage.matrix * transforms[id & 0xFFFFu] * vec4f(p, 0.0, 1.0);\n"
"  out.uv = vec2f(f32(s.y & 0xFFFFu), f32(s.y >> 16u)) / vec2f(2048.0, 2176.0);\n"
"  out.cx = (id >> 16u) * 5u;\n"
"  return out;\n"
"}\n"
"@fragment\n"
"fn fs_main(in: Out) -> @location(0) vec4f {\n"
"  let c = textureSampleLevel(tex, samp, in.uv, 0.0);\n"
"  if (c.a <= 0.0) { return vec4f(0.0); }\n"
"  let m = vec4f(cxforms[in.cx].x, cxforms[in.cx + 1u].y, cxforms[in.cx + 2u].z, cxforms[in.cx + 3u].w);\n"
"  let rgb = clamp(c.rgb / c.a * m.rgb + cxforms[in.cx + 4u].rgb, vec3f(0.0), vec3f(1.0));\n"
"  let a = clamp(c.a * m.a, 0.0, 1.0)"
#if HQM
HQ_PICK(" * hqm_at(vec2i(in.position.xy))", "")
#endif
";\n"
"  return vec4f(rgb * a, a);\n"
"}\n";

static void spr_clear(void)
{
	memset(g_spr.shelf, 0, sizeof(g_spr.shelf));
	for (int p = 0; p < g_spr.pages; p++) g_spr.shelf[p][0].h = SPR_HIGH;
	memset(g_spr.shape, 0, SPR_SHAPES * sizeof(SprShape));
	memset(g_spr.link, 0, SPR_LINKS * sizeof(SprLink));
	for (int i = 0; i < SPR_ITEMS; i++) g_spr.item[i].shape = -1;
	g_spr.wait_n = 0;
	g_spr.stage[0] = g_spr.stage[1] = 0;
	spr_drop();
}

// rp: the description of the ordinary draw pipelines. Also called again for a new device.
static void spr_create(WebGPURenderContext* ctx, WGPURenderPipelineDescriptor rp, const WGPUDepthStencilState* masked)
{
	const char* e = getenv("BBR_SPRITES");
	g_spr.on = 0;
	g_spr.wait_n = 0;
	if ((e != NULL && atoi(e) == 0) || hqs_on() != 2 || scn_on()) return;
#if HQM
	if (hqm_bgl == NULL) return;
#endif
	e = getenv("BBR_SPRITES_LOG");
	g_spr.log = e != NULL && atoi(e) != 0;
	e = getenv("BBR_LOWMEM");
	g_spr.pages = e != NULL && atoi(e) != 0 ? 2 : SPR_PAGES;
	if (g_spr.item == NULL) g_spr.item = (SprItem*) malloc(SPR_ITEMS * sizeof(SprItem));
	if (g_spr.shape == NULL) g_spr.shape = (SprShape*) malloc(SPR_SHAPES * sizeof(SprShape));
	if (g_spr.link == NULL) g_spr.link = (SprLink*) malloc(SPR_LINKS * sizeof(SprLink));
	if (g_spr.known == NULL) g_spr.known = (uint64_t*) calloc(SPR_KNOWN, sizeof(uint64_t));
	if (g_spr.wait == NULL) g_spr.wait = (SprEl*) malloc(SPR_WAIT * sizeof(SprEl));
	if (!g_spr.item || !g_spr.shape || !g_spr.link || !g_spr.known || !g_spr.wait) return;

	WGPUBindGroupLayoutEntry le[2] = {0};
	le[0].binding = 0;
	le[0].visibility = WGPUShaderStage_Fragment;
	le[0].texture.sampleType = WGPUTextureSampleType_Float;
	le[0].texture.viewDimension = WGPUTextureViewDimension_2D;
	le[1].binding = 1;
	le[1].visibility = WGPUShaderStage_Fragment;
	le[1].sampler.type = WGPUSamplerBindingType_Filtering;
	WGPUBindGroupLayoutDescriptor ld = {0};
	ld.entryCount = 2;
	ld.entries = le;
	WGPUBindGroupLayout bgl = wgpuDeviceCreateBindGroupLayout(ctx->device, &ld);
	WGPUBindGroupLayout all[4] = { ctx->vertex_storage_bgl, ctx->vertex_uniform_bgl, bgl, hqm_bgl };
	WGPUPipelineLayoutDescriptor pd = {0};
	pd.bindGroupLayoutCount = all[3] != NULL ? 4 : 3;
	pd.bindGroupLayouts = all;
	WGPUPipelineLayout layout = wgpuDeviceCreatePipelineLayout(ctx->device, &pd);
	WGPUShaderModule module = create_shader(ctx->device, spr_wgsl, "sprite_shader");
	WGPUBlendState over = {0};
	over.color = (WGPUBlendComponent){ WGPUBlendOperation_Add, WGPUBlendFactor_One, WGPUBlendFactor_OneMinusSrcAlpha };
	over.alpha = over.color;
	WGPUColorTargetState ct = {0};
	ct.format = ctx->surface_format;
	ct.blend = &over;
	ct.writeMask = WGPUColorWriteMask_All;
	WGPUFragmentState fs = {0};
	fs.module = module;
	fs.entryPoint = WGPU_LABEL("fs_main");
	fs.targetCount = 1;
	fs.targets = &ct;
	rp.label = WGPU_LABEL("sprite_pipeline");
	rp.layout = layout;
	rp.vertex.module = module;
	rp.vertex.entryPoint = WGPU_LABEL("vs_main");
	rp.fragment = &fs;
	g_spr.pipe[0] = wgpuDeviceCreateRenderPipeline(ctx->device, &rp);
	rp.label = WGPU_LABEL("sprite_masked_pipeline");
	rp.depthStencil = masked;
	g_spr.pipe[1] = wgpuDeviceCreateRenderPipeline(ctx->device, &rp);
	wgpuShaderModuleRelease(module);
	wgpuPipelineLayoutRelease(layout);

	WGPUSamplerDescriptor sd = {0};
	sd.addressModeU = sd.addressModeV = sd.addressModeW = WGPUAddressMode_ClampToEdge;
	sd.magFilter = sd.minFilter = WGPUFilterMode_Linear;
	sd.mipmapFilter = WGPUMipmapFilterMode_Nearest;
	sd.maxAnisotropy = 1;
	WGPUSampler samp = wgpuDeviceCreateSampler(ctx->device, &sd);
	int ok = g_spr.pipe[0] != NULL && g_spr.pipe[1] != NULL && samp != NULL;
	for (int p = 0; p < g_spr.pages && ok; p++)
	{
		WGPUTextureDescriptor td = {0};
		td.label = WGPU_LABEL("sprites");
		td.usage = WGPUTextureUsage_TextureBinding | WGPUTextureUsage_CopyDst;
		td.dimension = WGPUTextureDimension_2D;
		td.size = (WGPUExtent3D){ SPR_PAGE, SPR_HIGH, 1 };
		td.format = WGPUTextureFormat_RGBA8Unorm;
		td.mipLevelCount = 1;
		td.sampleCount = 1;
		g_spr.tex[p] = wgpuDeviceCreateTexture(ctx->device, &td);
		if (g_spr.tex[p] == NULL) { ok = 0; break; }
		WGPUBindGroupEntry en[2] = {0};
		en[0].binding = 0;
		en[0].textureView = wgpuTextureCreateView(g_spr.tex[p], NULL);
		en[1].binding = 1;
		en[1].sampler = samp;
		WGPUBindGroupDescriptor bd = {0};
		bd.layout = bgl;
		bd.entryCount = 2;
		bd.entries = en;
		g_spr.bg[p] = wgpuDeviceCreateBindGroup(ctx->device, &bd);
		ok = g_spr.bg[p] != NULL;
	}
	spr_clear();
	g_spr.on = ok;
}

// --- Room: every page is cut into shelves; the ones not used for longest are emptied first.
static void spr_free_item(int i)
{
	SprItem* it = &g_spr.item[i];
	int* at = &g_spr.shape[it->shape].first;   // places from 1
	while (*at != 0 && *at != i + 1) at = &g_spr.item[*at - 1].next;
	if (*at != 0) *at = it->next;
	it->shape = -1;
}

static int spr_room(int w, int h, int* page, int* x, int* y)
{
	const int H = (h + 15) & ~15;
	int bp = -1, by = 0, bh = 0;
	u32 best = 0xFFFFFFFFu;
	if (w > SPR_PAGE || H > SPR_HIGH) return 0;
	for (int p = 0; p < g_spr.pages; p++)
		for (int r = 0; r < SPR_ROWS; r += g_spr.shelf[p][r].h / 16)
		{
			SprShelf* s = &g_spr.shelf[p][r];
			if (s->x == 0 || s->h < H || s->h > H + H / 2 + 16 || s->x + w > SPR_PAGE) continue;
			*page = p; *x = s->x; *y = r * 16;
			s->x += w; s->used = hqs_clock;
			return 1;
		}
	// Shelves side by side that are high enough together, by the last use of any of them; empty ones count as never.
	for (int p = 0; p < g_spr.pages; p++)
		for (int r = 0; r < SPR_ROWS; r += g_spr.shelf[p][r].h / 16)
		{
			u32 used = 0;
			int sum = 0;
			for (int q = r; q < SPR_ROWS && sum < H; q += g_spr.shelf[p][q].h / 16)
			{
				const SprShelf* s = &g_spr.shelf[p][q];
				if (s->x != 0 && s->used + 1 > used) used = s->used + 1;
				sum += s->h;
			}
			if (sum < H || used >= hqs_clock) continue;   // too low, or drawn in this picture or the last one
			if (used < best || (used == best && sum < bh)) { best = used; bp = p; by = r; bh = sum; }
		}
	if (bp < 0) return 0;
	for (int i = 0; i < SPR_ITEMS && best != 0; i++)
	{
		const SprItem* it = &g_spr.item[i];
		if (it->shape >= 0 && it->page == bp && it->y >= by * 16 && it->y < by * 16 + bh) spr_free_item(i);
	}
	memset(&g_spr.shelf[bp][by], 0, (size_t) (bh / 16) * sizeof(SprShelf));
	g_spr.shelf[bp][by] = (SprShelf){ H, w, hqs_clock };
	if (bh > H) g_spr.shelf[bp][by + H / 16] = (SprShelf){ bh - H, 0, 0 };
	*page = bp; *x = 0; *y = by * 16;
	return 1;
}


static SprShape* spr_shape(uint64_t a, uint64_t b)
{
	u32 j = (u32) ((a * 0x9E3779B97F4A7C15ull ^ b * 0xC2B2AE3D27D4EB4Full) >> 40) & (SPR_SHAPES - 1);
	SprShape* old = NULL;
	for (int i = 0; i < 16; i++, j = (j + 1) & (SPR_SHAPES - 1))
	{
		SprShape* s = &g_spr.shape[j];
		if (s->set && s->a == a && s->b == b) { s->held = hqs_clock; return s; }
		if (old == NULL || (old->set && (!s->set || s->held < old->held))) old = s;
	}
	if (old->set && old->held + 60 > hqs_clock) return NULL;
	while (old->first != 0) spr_free_item(old->first - 1);
	memset(old, 0, sizeof(*old));
	old->set = 1; old->a = a; old->b = b; old->held = hqs_clock;
	return old;
}

// Puts painted pixels into the pool. it: all but the place. The new item, or -1.
static int spr_store(WebGPURenderContext* ctx, SprShape* sh, SprItem it, const u32* px)
{
	int free_at = -1;
	if (!spr_room(it.w, it.h, &it.page, &it.x, &it.y)) return -1;
	for (int i = 0; i < SPR_ITEMS && free_at < 0; i++)
	{
		const int j = (g_spr.item_at + i) % SPR_ITEMS;
		if (g_spr.item[j].shape < 0) free_at = j;
	}
	if (free_at < 0) return -1;
	g_spr.item_at = free_at + 1;
	WGPUTexelCopyTextureInfo to = {0};
	to.texture = g_spr.tex[it.page];
	to.origin.x = (u32) it.x; to.origin.y = (u32) it.y;
	to.aspect = WGPUTextureAspect_All;
	WGPUTexelCopyBufferLayout lay = {0};
	lay.bytesPerRow = (u32) it.w * 4;
	lay.rowsPerImage = (u32) it.h;
	WGPUExtent3D size = { (u32) it.w, (u32) it.h, 1 };
	wgpuQueueWriteTexture(ctx->queue, &to, px, (size_t) it.w * (size_t) it.h * 4, &lay, &size);
	it.shape = (int) (sh - g_spr.shape);
	it.next = sh->first;
	g_spr.item[free_at] = it;
	sh->first = free_at + 1;
	return free_at;
}

// --- The file: a head of 16 bytes, then records, added to as sprites are painted. Only whole records with the right
// sums count, and only those of this game's data; what is damaged is written over.
#define SPR_MAGIC 0x52505342u
#define SPR_ART 0x@ART@ull   // of the scripts that change the art (art_sum)
static u32 spr_head(const SprRec* r) { return (u32) (spr_mix(11, r, offsetof(SprRec, head)) >> 32); }

// Runs of one value: count | top bit, value. Others: count, values.
static size_t spr_pack(const u32* px, size_t n, u32* o)
{
	size_t m = 0, i = 0;
	while (i < n)
	{
		size_t j = i + 1;
		while (j < n && px[j] == px[i]) j++;
		if (j - i >= 3) { o[m++] = (u32) (j - i) | 0x80000000u; o[m++] = px[i]; i = j; continue; }
		const size_t at = m++;
		const size_t from = i;
		while (i < n && !(i + 2 < n && px[i] == px[i + 1] && px[i] == px[i + 2])) o[m++] = px[i++];
		o[at] = (u32) (i - from);
	}
	return m;
}

static int spr_unpack(const u32* o, size_t m, u32* px, size_t n)
{
	size_t i = 0, at = 0;
	while (i < m)
	{
		const u32 t = o[i++];
		const size_t k = t & 0x7FFFFFFFu;
		if (k == 0 || k > n - at || i >= m) return 0;
		if (t & 0x80000000u) { const u32 v = o[i++]; for (size_t q = 0; q < k; q++) px[at++] = v; }
		else
		{
			if (k > m - i) return 0;
			memcpy(px + at, o + i, k * 4);
			i += k; at += k;
		}
	}
	return at == n;
}

static int SDLCALL spr_writer(void* unused)
{
	(void) unused;
	SDL_LockMutex(g_spr.lock);
	for (;;)
	{
		SprJob* j = g_spr.job;
		if (j == NULL) { if (g_spr.quit) break; SDL_WaitCondition(g_spr.more, g_spr.lock); continue; }
		g_spr.job = j->next;
		if (g_spr.job == NULL) g_spr.job_end = &g_spr.job;
		SDL_UnlockMutex(g_spr.lock);
		const size_t n = (size_t) j->r.w * (size_t) j->r.h;
		u32* o = (u32*) malloc((n + n / 2 + 4) * 4);
		const size_t m = o != NULL ? spr_pack(j->px, n, o) : 0;
		j->r.bytes = (u32) (m * 4);
		j->r.check = (u32) (spr_mix(7, o, m * 4) >> 32);
		j->r.head = spr_head(&j->r);
		// The disk has its own lock: the game looks pictures up under the other one, and must not wait for a slow write.
		Sint64 at = 0;
		SDL_LockMutex(g_spr.disk);
		if (m != 0 && g_spr.io != NULL && g_spr.end + (Sint64) (sizeof(SprRec) + m * 4) < SPR_FILE_MAX)
		{
			if (SDL_SeekIO(g_spr.io, g_spr.end, SDL_IO_SEEK_SET) == g_spr.end && SDL_WriteIO(g_spr.io, &j->r, sizeof(SprRec)) == sizeof(SprRec)
			    && SDL_WriteIO(g_spr.io, o, m * 4) == m * 4)
			{
				at = g_spr.end + (Sint64) sizeof(SprRec);
				g_spr.end += (Sint64) (sizeof(SprRec) + m * 4);
			}
		}
		SDL_UnlockMutex(g_spr.disk);
		SDL_LockMutex(g_spr.lock);
		if (at == 0) g_spr.lost++;
		if (at != 0 && j->saved >= 0) { g_spr.saved[j->saved].r = j->r; g_spr.saved[j->saved].at = at; }
		g_spr.job_bytes -= n * 4;
		free(o);
		free(j);
	}
	SDL_UnlockMutex(g_spr.lock);
	return 0;
}

static int spr_head_of(const SprRec* r) { return (int) (spr_mix(r->a, &r->b, 8) >> 40) & 4095; }

// With the lock held. at = 0: not in the file yet.
static int spr_index(const SprRec* r, Sint64 at)
{
	SprSaved* p = (SprSaved*) hqs_grow(g_spr.saved, &g_spr.saved_cap, (size_t) g_spr.saved_n + 1, sizeof(SprSaved));
	if (p == NULL) return -1;
	g_spr.saved = p;
	int* head = &g_spr.heads[spr_head_of(r)];   // places from 1
	p[g_spr.saved_n] = (SprSaved){ *r, at, *head };
	*head = ++g_spr.saved_n;
	return g_spr.saved_n - 1;
}

static int spr_is_known(uint64_t id, int add)
{
	u32 j = (u32) (id >> 20) & (SPR_KNOWN - 1);
	while (g_spr.known[j] != 0) { if (g_spr.known[j] == id) return 1; j = (j + 1) & (SPR_KNOWN - 1); }
	if (add && g_spr.known_n < SPR_KNOWN * 3 / 4) { g_spr.known[j] = id; g_spr.known_n++; }
	return 0;
}

// Hands a painted picture over to be written; j is not the caller's any more.
static void spr_send(SprJob* j, int index)
{
	const size_t bytes = (size_t) j->r.w * (size_t) j->r.h * 4;
	const size_t most = (g_spr.pages < SPR_PAGES ? 16u : 64u) << 20;
	if (g_spr.file != 1) { free(j); return; }
	SDL_LockMutex(g_spr.lock);
	while (g_spr.job_bytes + bytes > most && g_spr.job_bytes != 0)
	{
		SDL_UnlockMutex(g_spr.lock);
		if (!g_spr.bake) { free(j); return; }
		SDL_Delay(2);   // every picture counts then: the writer may catch up
		SDL_LockMutex(g_spr.lock);
	}
	j->next = NULL;
	j->r.magic = SPR_MAGIC; j->r.sum = g_spr.sum;
	j->r.stage[0] = g_spr.size[0]; j->r.stage[1] = g_spr.size[1];
	j->saved = index ? spr_index(&j->r, 0) : -1;
	*g_spr.job_end = j;
	g_spr.job_end = &j->next;
	g_spr.job_bytes += bytes;
	SDL_SignalCondition(g_spr.more);
	SDL_UnlockMutex(g_spr.lock);
}

static void spr_save(const SprRec* r, const u32* px)
{
	const size_t bytes = (size_t) r->w * (size_t) r->h * 4;
	SprJob* j = g_spr.file == 1 ? (SprJob*) malloc(sizeof(SprJob) + bytes) : NULL;
	if (j == NULL) return;
	j->r = *r;
	memcpy(j->px, px, bytes);
	spr_send(j, 0);
}

// sprites-start.bin beside the program is what a new player's file starts as. The build makes it (spr_bake).
static void spr_seed(const char* path)
{
	char from[1024];
	const char *e = getenv("BBR_SPRITES_SEED"), *base = SDL_GetBasePath();
	if (e != NULL && atoi(e) == 0 && e[0] == '0' && e[1] == 0) return;
	if (e != NULL && e[0] != 0) snprintf(from, sizeof(from), "%s", e);
	else snprintf(from, sizeof(from), "%ssprites-start.bin", base != NULL ? base : "");
	SDL_PathInfo a, b;
	if (!SDL_GetPathInfo(from, &a)) return;
	// A file of an older build holds nothing of use: its first picture says which build it is of.
	struct { u32 head[4]; SprRec r; } first;
	memset(&first, 0, sizeof(first));
	SDL_IOStream* old = SDL_IOFromFile(path, "rb");
	int same = 0;
	if (old != NULL)
	{
		same = SDL_ReadIO(old, first.head, 16) == 16 && SDL_ReadIO(old, &first.r, sizeof(first.r)) == sizeof(first.r)
		    && first.head[0] == SPR_MAGIC && first.head[1] == SPR_VERSION && first.r.sum == g_spr.sum;
		SDL_CloseIO(old);
	}
	if (same && SDL_GetPathInfo(path, &b) && b.size >= a.size) return;
	const int ok = SDL_CopyFile(from, path);
	fprintf(stderr, "sprites: started from %s (%d MB): %s\n", from, (int) (a.size >> 20), ok ? "ok" : SDL_GetError());
}

static int SDLCALL spr_worker(void* unused);

static void spr_open(const WebGPURenderContext* ctx)
{
	g_spr.file = -1;
	g_spr.path[0] = 0;
	g_spr.saved_n = 0;
	memset(g_spr.heads, 0, sizeof(g_spr.heads));
	g_spr.stop = 0; g_spr.fill = 1; g_spr.ids_n = 0;
	g_spr.out = NULL; g_spr.out_end = &g_spr.out; g_spr.out_bytes = 0;
	SDL_SetAtomicInt(&g_spr.opened, 0);
	if (g_spr.lock == NULL) g_spr.lock = SDL_CreateMutex();
	if (g_spr.disk == NULL) g_spr.disk = SDL_CreateMutex();
	if (g_spr.more == NULL) g_spr.more = SDL_CreateCondition();
	if (g_spr.todo == NULL) g_spr.todo = SDL_CreateCondition();
	if (!g_spr.lock || !g_spr.disk || !g_spr.more || !g_spr.todo) { g_spr.on = 0; return; }
	const char* e = getenv("BBR_SPRITES_FILE");
	if (e != NULL && atoi(e) == 0) goto start;
	// Of the game's data: all sizes, and one row in every 2000 or so.
	const size_t size[5] = { ctx->shape_data_size, ctx->color_data_size, ctx->uninv_mat_data_size, ctx->static_gradient_count, scan_fill_n };
	g_spr.sum = spr_mix(SPR_VERSION, size, sizeof(size));
	const size_t rows = ctx->shape_data_size / 16;
	for (size_t i = 0; i < rows; i += rows / 4096 + 1) g_spr.sum = spr_mix(g_spr.sum, (const u8*) ctx->shape_data + i * 16, 16);
	if (ctx->color_data != NULL) g_spr.sum = spr_mix(g_spr.sum, ctx->color_data, ctx->color_data_size);
	g_spr.list_sum = g_spr.sum;
	// And of what changes the art without changing that data: a picture painted before such a change is not used again.
	const uint64_t art = SPR_ART;
	g_spr.sum = spr_mix(g_spr.sum, &art, sizeof(art));

	const char* dir = getenv("SWF_SO_STORE_DIR");
	if (dir != NULL && strcmp(dir, "save-unlocked") == 0) dir = "save";   // the painted art is the same
	if (dir != NULL && dir[0] != 0)
	{
		SDL_CreateDirectory(dir);   // a new player has no save folder yet: the loading bar draws before the game's first save
		snprintf(g_spr.path, sizeof(g_spr.path), "%s/sprites.bin", dir);
	}
	else { dir = SDL_GetBasePath(); snprintf(g_spr.path, sizeof(g_spr.path), "%ssprites.bin", dir != NULL ? dir : ""); }
	g_spr.file = 2;
start:
	g_spr.worker = SDL_CreateThread(spr_worker, "pictures", NULL);
	if (g_spr.worker == NULL) { g_spr.file = -1; g_spr.on = 0; }
}

// Copies the start pictures if need be and reads what is in the file. In spr_worker, before the game looks at any of it.
static void spr_open_file(void)
{
	const char* path = g_spr.path;
	spr_seed(path);
	const u32 want[4] = { SPR_MAGIC, SPR_VERSION, (u32) sizeof(SprRec), 0 };
	u32 have[4] = {0};
	g_spr.io = SDL_IOFromFile(path, "r+b");
	const Sint64 bytes = g_spr.io != NULL ? SDL_GetIOSize(g_spr.io) : 0;
	if (g_spr.io == NULL || bytes > SPR_FILE_MAX - (4 << 20) || SDL_ReadIO(g_spr.io, have, 16) != 16 || memcmp(have, want, 16) != 0)
	{
		if (g_spr.io != NULL) SDL_CloseIO(g_spr.io);
		g_spr.io = SDL_IOFromFile(path, "w+b");
		if (g_spr.io == NULL) return;   // cannot be written, or a second game has it
		if (SDL_WriteIO(g_spr.io, want, 16) != 16) { SDL_CloseIO(g_spr.io); g_spr.io = NULL; return; }
		g_spr.end = 16;
	}
	else
		for (g_spr.end = 16;;)
		{
			SprRec r;
			if (SDL_SeekIO(g_spr.io, g_spr.end, SDL_IO_SEEK_SET) != g_spr.end || SDL_ReadIO(g_spr.io, &r, sizeof(r)) != sizeof(r)) break;
			const Sint64 at = g_spr.end + (Sint64) sizeof(r);
			if (r.magic != SPR_MAGIC || r.head != spr_head(&r) || r.bytes == 0 || (r.bytes & 3) != 0 || at + (Sint64) r.bytes > bytes
			    || r.w <= 0 || r.h <= 0 || r.w > SPR_PAGE || r.h > SPR_HIGH) break;
			if (r.sum == g_spr.sum && r.kind == 1) spr_index(&r, at);
			if (r.sum == g_spr.sum && r.kind == 2 && r.w <= 2 * SPR_SET && r.h == 1 && r.bytes <= 4u * SPR_SET * 4)
			{
				u32 o[4 * SPR_SET], q[2 * SPR_SET]; uint64_t id[SPR_SET];
				if (SDL_ReadIO(g_spr.io, o, r.bytes) == r.bytes && (u32) (spr_mix(7, o, r.bytes) >> 32) == r.check
				    && spr_unpack(o, r.bytes / 4, q, (size_t) r.w))
				{
					memcpy(id, q, (size_t) r.w * 4);
					uint64_t* to = (uint64_t*) hqs_grow(g_spr.ids, &g_spr.ids_cap, g_spr.ids_n + SPR_SET, 8);
					if (to != NULL) { g_spr.ids = to; for (int i = 0; i < r.w / 2; i++) to[g_spr.ids_n++] = id[i]; }
				}
			}
			g_spr.end = at + (Sint64) r.bytes;
		}
}

// The file has been read: from now on the game uses it.
static void spr_opened(void)
{
	for (size_t i = 0; i < g_spr.ids_n; i++) if (g_spr.ids[i] != 0) spr_is_known(g_spr.ids[i], 1);
	g_spr.ids_n = 0;
	g_spr.file = -1;
	if (g_spr.io == NULL) return;
	g_spr.job = NULL; g_spr.job_end = &g_spr.job; g_spr.job_bytes = 0; g_spr.quit = 0;
	g_spr.thread = SDL_CreateThread(spr_writer, "sprites", NULL);
	if (g_spr.thread == NULL)
	{
		SDL_CloseIO(g_spr.io); g_spr.io = NULL;
		g_spr.saved_n = 0; memset(g_spr.heads, 0, sizeof(g_spr.heads));
		return;
	}
	g_spr.file = 1;
}

// The game closes, or its data changes: what waits is written.
static void spr_close(void)
{
	g_spr.wait_n = 0;
	g_spr.on = 0;
	if (g_spr.worker != NULL)
	{
		SDL_LockMutex(g_spr.lock);
		g_spr.stop = 1;
		SDL_SignalCondition(g_spr.todo);
		SDL_UnlockMutex(g_spr.lock);
		SDL_WaitThread(g_spr.worker, NULL);
		g_spr.worker = NULL;
		spr_drop();
		while (g_spr.out != NULL) { SprJob* j = g_spr.out; g_spr.out = j->next; free(j); }
		g_spr.out_end = &g_spr.out; g_spr.out_bytes = 0;
		g_spr.pend_n = 0;
	}
	if (g_spr.file == 1)
	{
		SDL_LockMutex(g_spr.lock);
		g_spr.quit = 1;
		SDL_SignalCondition(g_spr.more);
		SDL_UnlockMutex(g_spr.lock);
		SDL_WaitThread(g_spr.thread, NULL);
	}
	if (g_spr.io != NULL) SDL_CloseIO(g_spr.io);
	g_spr.io = NULL;
	g_spr.file = 0;
}

// Reads saved sprite i, on any thread. NULL: a damaged one, not asked for again, or (wait = 0) the disk is busy.
static SprJob* spr_read(int i, int wait)
{
	SDL_LockMutex(g_spr.lock);
	const SprSaved s = g_spr.saved[i];
	SDL_UnlockMutex(g_spr.lock);
	if (s.at <= 0) return NULL;
	const size_t n = (size_t) s.r.w * (size_t) s.r.h, m = s.r.bytes / 4;
	u32* o = (u32*) malloc(s.r.bytes);
	SprJob* j = (SprJob*) malloc(sizeof(SprJob) + n * 4);
	if (o == NULL || j == NULL) { free(o); free(j); return NULL; }
	if (wait) SDL_LockMutex(g_spr.disk);
	else if (!SDL_TryLockMutex(g_spr.disk)) { free(o); free(j); return NULL; }
	int ok = SDL_SeekIO(g_spr.io, s.at, SDL_IO_SEEK_SET) == s.at && SDL_ReadIO(g_spr.io, o, s.r.bytes) == s.r.bytes;
	SDL_UnlockMutex(g_spr.disk);
	ok = ok && (u32) (spr_mix(7, o, s.r.bytes) >> 32) == s.r.check && spr_unpack(o, m, j->px, n);
	free(o);
	if (!ok)
	{
		SDL_LockMutex(g_spr.lock); g_spr.saved[i].at = -1; SDL_UnlockMutex(g_spr.lock);
		free(j);
		return NULL;
	}
	j->next = NULL; j->r = s.r; j->saved = i; j->made = 0;
	return j;
}

// Puts a finished picture into the pool, and a painted one into the file. j is used up. The new item, or -1.
static int spr_finish(WebGPURenderContext* ctx, SprShape* sh, SprJob* j)
{
	const SprRec* r = &j->r;
	SprItem it = {0};
	it.w = r->w; it.h = r->h; it.x0 = r->x0; it.y0 = r->y0;
	it.phase[0] = r->phase[0]; it.phase[1] = r->phase[1];
	it.part = r->part; it.cut = r->cut;
	memcpy(it.k, r->k, sizeof(it.k));
	const int made = g_spr.bake ? 0 : sh != NULL ? spr_store(ctx, sh, it, j->px) : -1;
	if (sh != NULL)
	{
		if (made < 0) sh->wait = hqs_clock + 30;
		else { sh->known = 1; sh->over = r->over; sh->parts = r->parts; }
		if (!j->made) sh->linked = 1;
	}
	if (j->made) { g_spr.painted++; spr_send(j, 1); }
	else { g_spr.loaded++; free(j); }
	return made;
}

static int spr_load(WebGPURenderContext* ctx, SprShape* sh, int i)
{
	const Uint64 t0 = SDL_GetTicksNS();
	SprJob* j = spr_read(i, 0);
	const int made = j != NULL ? spr_finish(ctx, sh, j) : -1;
	g_spr.ns += SDL_GetTicksNS() - t0;
	return made;
}

// --- What spr_worker has been asked for
static int spr_pending(const SprShape* sh, int part)
{
	for (int i = 0; i < g_spr.pend_n; i++)
		if (g_spr.pend[i].a == sh->a && g_spr.pend[i].b == sh->b && g_spr.pend[i].part == part) return 1;
	return 0;
}

static void spr_unpend(uint64_t a, uint64_t b, int part)
{
	for (int i = 0; i < g_spr.pend_n; i++)
		if (g_spr.pend[i].a == a && g_spr.pend[i].b == b && g_spr.pend[i].part == part) { g_spr.pend[i] = g_spr.pend[--g_spr.pend_n]; return; }
}

static void spr_pend(uint64_t a, uint64_t b, int part, double px)
{
	const int i = g_spr.pend_n;
	if (i == (int) (sizeof(g_spr.pend) / sizeof(g_spr.pend[0]))) return;
	g_spr.pend_n++;
	g_spr.pend[i].a = a; g_spr.pend[i].b = b; g_spr.pend[i].part = part; g_spr.pend[i].px = px;
}

// Whether as much more may be asked for.
static int spr_may(double px)
{
	double all = px;
	for (int i = 0; i < g_spr.pend_n; i++) all += g_spr.pend[i].px;
	return g_spr.pend_n == 0 || (g_spr.pend_n < SPR_PENDS && all < (g_spr.pages < SPR_PAGES ? 4.0e6 : 10.0e6));
}

static void spr_work_free(SprWork* w)
{
	if (w == NULL) return;
	free(w->el); free(w->k); free(w->part); free(w->row); free(w->sub); free(w->ramp); free(w->piece);
	free(w);
}

static void spr_push(SprWork* w)
{
	SDL_LockMutex(g_spr.lock);
	SprWork** to = &g_spr.work[w->saved < 0];
	while (*to != NULL) to = &(*to)->next;
	w->next = NULL;
	*to = w;
	SDL_SignalCondition(g_spr.todo);
	SDL_UnlockMutex(g_spr.lock);
}

// What has not been begun is not wanted any more: another size, or other data.
static void spr_drop(void)
{
	if (g_spr.lock == NULL) return;
	SDL_LockMutex(g_spr.lock);
	SprWork* all[3] = { g_spr.work[0], g_spr.work[1], g_spr.half };
	g_spr.work[0] = g_spr.work[1] = g_spr.half = NULL;
	g_spr.ahead_n = g_spr.ahead_at = 0;
	SDL_UnlockMutex(g_spr.lock);
	for (int q = 0; q < 3; q++)
		for (SprWork *w = all[q], *next; w != NULL; w = next)
		{
			next = w->next;
			for (int i = 0; i < w->pieces; i++) spr_unpend(w->a, w->b, w->piece[i].tile ? w->piece[i].tile : w->piece[i].rec.part);
			spr_work_free(w);
		}
}

// Asks for saved sprite i. 0 = not now.
static int spr_read_later(const SprShape* sh, int part, int i)
{
	const double px = (double) g_spr.saved[i].r.w * g_spr.saved[i].r.h;
	if (!spr_may(px)) return 0;
	SprWork* w = (SprWork*) calloc(1, sizeof(SprWork));
	if (w == NULL || (w->piece = (SprPiece*) calloc(1, sizeof(SprPiece))) == NULL) { free(w); return 0; }
	w->saved = i; w->a = sh->a; w->b = sh->b; w->pieces = 1;
	w->piece[0].rec.part = part;
	spr_pend(sh->a, sh->b, part, px);
	spr_push(w);
	return 1;
}

// --- Painting
static void spr_inverse(const double k[6], double v[4])
{
	const double det = k[0] * k[4] - k[1] * k[3];
	v[0] = k[4] / det; v[1] = -k[1] / det; v[2] = -k[3] / det; v[3] = k[0] / det;
}

static int spr_entry(double u, int spread)
{
	const int i = (int) (u < -1.0e8 ? -1.0e8 : u > 1.0e8 ? 1.0e8 : u);
	if (spread == 1) { const int r = i & 511; return r < 511 - r ? r : 511 - r; }
	if (spread == 2) return i & 255;
	return i < 0 ? 0 : i > 255 ? 255 : i;
}


// Adds part e, n[x] sub-pixels of 16 in each pixel, of pixel row y to the group's row g (premultiplied, 0 to 255).
static int spr_row(const SprPart* e, const u8* ramp, const int* n, float (*g)[4], int x0, int from, int to, int y, const double k[6])
{
	if (e->solid)
	{
		const float* c = e->c;
		const float a = e->A / 16.0f, q[4] = { rintf(c[0] * 255.0f) * a, rintf(c[1] * 255.0f) * a, rintf(c[2] * 255.0f) * a, 255.0f * a };
		for (int x = from; x < to; x++)
			for (int j = 0; j < 4; j++) g[x][j] += (float) n[x] * q[j];
		return 1;
	}
	if (!e->ok) return 0;
	const u32 type = e->sx & 0xFFu;
	const int spread = (int) (e->sx >> 8) & 3;
	const float* m = e->m;
	const double f = e->f;
	double v[4];
	spr_inverse(k, v);
	const double Y = y - k[5];
	for (int x = from; x < to; x++)
	{
		if (n[x] == 0) continue;
		const double X = x0 + x - k[2], lx = v[0] * X + v[1] * Y, ly = v[2] * X + v[3] * Y;   // Flash reads the ramp at the pixel's corner
		const double s = m[0] * lx + m[4] * ly + m[12], t = m[1] * lx + m[5] * ly + m[13];
		int i;
		if (type == 0x10u) i = spr_entry(floor(s * 256.0 + 0.0005), spread);
		else
		{
			const double px = s * 512.0 - 256.0, py = t * 512.0 - 256.0;
			if (type == 0x12u)
			{
				const double r = sqrt(px * px + py * py);
				i = spr_entry(rint(spread == 0 && r < 8.0 ? 8.0 : r), spread);
			}
			else
			{
				double dx = f - px / 256.0, dy = -py / 256.0;
				const double l = sqrt(dx * dx + dy * dy);
				i = 0;
				if (l >= 0.00001)
				{
					dx /= l; dy /= l;
					const double under = sqrt(fmax(1.0 - f * f * dy * dy, 0.0)) + f * dx;
					if (fabs(under) >= 0.00001) i = spr_entry(rint(l / under * 256.0), spread);
				}
			}
		}
		const u8* c = ramp + 4 * i;
		const float a = (float) n[x] * (float) c[3] * (e->A / (16.0f * 255.0f));
		g[x][0] += a * c[0]; g[x][1] += a * c[1]; g[x][2] += a * c[2]; g[x][3] += a * 255.0f;
	}
	return 1;
}


static int (*spr_of)[2] = NULL; static size_t spr_of_cap = 0;   // per item: whose it is, its part

static int spr_items(size_t n)
{
	HqsItem* q = (HqsItem*) hqs_grow(hqs_items, &hqs_item_cap, n, sizeof(HqsItem));
	if (q == NULL) return 0;
	hqs_items = q;
	int (*o)[2] = hqs_grow(spr_of, &spr_of_cap, n, sizeof(*spr_of));
	if (o == NULL) return 0;
	spr_of = o;
	return 1;
}

#define SPR_TILE 504                   // with 2 px more and 2 clear ones all round: 512, 16 on a page
#define SPR_TILE_PART 1000000          // part of a tile: this + 1000 * (row + 500) + column + 500

static SprWork* spr_work_new(SprShape* sh, int n, int pieces)
{
	SprWork* w = (SprWork*) calloc(1, sizeof(SprWork));
	if (w == NULL) return NULL;
	w->saved = -1;
	w->sh = sh; w->a = sh->a; w->b = sh->b;
	w->n = n; w->grow = 1.0;
	w->pieces = pieces;
	w->box[0] = w->box[1] = 0x7FFFFFFF; w->box[2] = w->box[3] = -0x7FFFFFFF;
	w->k = (double (*)[6]) calloc((size_t) n, sizeof(*w->k));
	w->piece = (SprPiece*) calloc((size_t) pieces, sizeof(SprPiece));
	if (w->k == NULL || w->piece == NULL) { spr_work_free(w); return NULL; }
	return w;
}

// Takes items [0, m) of hqs_items over into w, placed by w->k[who]. part: only that paint of them, or -1.
static int spr_work_add(const WebGPURenderContext* ctx, SprWork* w, u32 m, int who, int part)
{
	// Of the items that are painted together each sub-pixel belongs to the topmost.
	if (part < 0)
	{
		for (u32 a = 0, i = 1; i <= m; i++)
			if (i == m || hqs_items[i].breaks)
			{
				if (i - a > 1 && !hqs_visible(hqs_items + a, i - a)) return 0;
				a = i;
			}
	}
	else
	{
		u32 a = 0, b;
		while (a < m && spr_of[a][1] != part) a++;
		for (b = a; b < m && spr_of[b][1] == part; b++) {}
		if (b - a > 1 && !hqs_visible(hqs_items + a, b - a)) return 0;
	}
	HQS_GROW(w->part, w->part_cap, (size_t) w->m + m);
	for (u32 i = 0; i < m; i++)
	{
		const HqsItem* e = &hqs_items[i];
		if (part >= 0 && spr_of[i][1] != part) continue;
		SprPart* q = &w->part[w->m];
		memset(q, 0, sizeof(*q));
		q->y0 = e->y0; q->rows = e->rows; q->solid = e->solid; q->A = e->A; q->sx = e->sx; q->who = who;
		q->breaks = part < 0 && (i == 0 ? w->m != 0 : e->breaks);
		q->at = w->row_n;
		HQS_GROW(w->row, w->row_cap, w->row_n + (size_t) e->rows + 1);
		for (int r = 0; r < e->rows; r++)
		{
			const HqsRow s = hqs_row[e->at + (size_t) r];
			const size_t c = s.b - s.a;
			HQS_GROW(w->sub, w->sub_cap, w->sub_n + c + 1);
			w->row[w->row_n].a = (u32) w->sub_n; w->row[w->row_n++].b = (u32) (w->sub_n + c);
			if (c == 0) continue;
			memcpy(w->sub + w->sub_n, hqs_sub + s.a, c * sizeof(HqsSub));
			w->sub_n += c;
			if (hqs_sub[s.a].x0 < w->box[0]) w->box[0] = hqs_sub[s.a].x0;
			if (hqs_sub[s.b - 1].x1 > w->box[2]) w->box[2] = hqs_sub[s.b - 1].x1;
			if (e->y0 + r < w->box[1]) w->box[1] = e->y0 + r;
			if (e->y0 + r + 1 > w->box[3]) w->box[3] = e->y0 + r + 1;
		}
		const u32 id = e->sy & 0xFFFFu;
		if (e->solid)
		{
			const float* c = hqs_color(ctx, id);
			if (c == NULL) return 0;
			memcpy(q->c, c, sizeof(q->c));
		}
		else
		{
			HQS_GROW(w->ramp, w->ramp_cap, w->ramp_n + 1024);
			memcpy(w->ramp + w->ramp_n, (const u8*) ctx->gradient_data + (size_t) id * 1024, 1024);
			q->ramp = w->ramp_n;
			w->ramp_n += 1024;
			q->ok = invert_4x4_matrix((const float*) ctx->uninv_mat_data + (size_t) id * 16, q->m);
			if ((e->sx >> 8 & 3) != 0) { q->m[12] += (0.5f - q->m[12]) / 256.0f; q->m[13] += (0.5f - q->m[13]) / 256.0f; }
			const double f = ((double) (e->sy >> 16) - 32768.0) / 16384.0;
			q->f = f < -0.9765625 ? -0.9765625 : f > 0.9765625 ? 0.9765625 : f;
		}
		w->m++;
	}
	return 1;
}

// All is scanned: how large the pieces become. 0 = too large, or nothing of it is inside the clip.
static int spr_work_ready(SprWork* w, const SprShape* sh)
{
	for (int i = 0; i < w->pieces; i++)
	{
		SprPiece* p = &w->piece[i];
		SprRec* rec = &p->rec;
		const int* clip = p->clip;
		int x0 = w->box[0], y0 = w->box[1], x1 = w->box[2], y1 = w->box[3];
		if (x1 <= x0 || y1 <= y0) { x0 = y0 = 0; x1 = y1 = 4; }   // nothing: one clear pixel
		x0 >>= 2; y0 >>= 2; x1 = (x1 + 3) >> 2; y1 = (y1 + 3) >> 2;
		rec->cut = 0;
		if (p->clipped)
		{
			if (x0 < clip[0]) { x0 = clip[0]; rec->cut |= 1; }
			if (y0 < clip[1]) { y0 = clip[1]; rec->cut |= 2; }
			if (x1 > clip[2]) { x1 = clip[2]; rec->cut |= 4; }
			if (y1 > clip[3]) { y1 = clip[3]; rec->cut |= 8; }
			if (x1 <= x0 || y1 <= y0) { if (!p->tile) return 0; p->none = 1; x0 = clip[0]; y0 = clip[1]; x1 = x0 + 1; y1 = y0 + 1; }
		}
		p->x0 = x0; p->y0 = y0; p->w = x1 - x0;
		p->W = p->w + 4; p->H = y1 - y0 + 4;   // two clear pixels all round
		if (p->W > SPR_PAGE || p->H > SPR_HIGH) return 0;
		rec->kind = 1;
		rec->a = w->a; rec->b = w->b;
		rec->over = sh->over; rec->parts = sh->parts;
		rec->x0 = x0 - 2; rec->y0 = y0 - 2; rec->w = p->W; rec->h = p->H;
	}
	return 1;
}

// Paints piece i of w, on any thread. NULL: no memory, or (*bad) it cannot be painted.
static SprJob* spr_fill(const SprWork* work, int i, int* bad)
{
	const SprPiece* p = &work->piece[i];
	const u32 m = work->m;
	const int x0 = p->x0, y0 = p->y0, w = p->w, W = p->W, H = p->H, y1 = y0 + H - 4;
	const size_t all = (size_t) W * (size_t) H;
	SprJob* job = (SprJob*) calloc(1, sizeof(SprJob) + all * 4);
	int* n = (int*) calloc((size_t) w + 2, sizeof(int));
	float (*g)[4] = malloc(2 * (size_t) w * sizeof(*g));   // the group's row, then the picture's
	*bad = 0;
	if (job == NULL || n == NULL || g == NULL) { free(job); free(n); free(g); return NULL; }
	float (*pic)[4] = g + w;
	u32* px = job->px;
	job->r = p->rec; job->saved = -1; job->made = 1;
	for (int y = y0; y < y1 && !p->none; y++)
	{
		int from = w, to = 0;   // what of the group's row is used
		memset(g, 0, 2 * (size_t) w * sizeof(*g));
		for (u32 q = 0; q < m; q++)
		{
			const SprPart* e = &work->part[q];
			int lo = w, hi = 0;
			if (4 * y + 4 > e->y0 && 4 * y < e->y0 + e->rows)
				for (int r = 4 * y - e->y0; r < 4 * y - e->y0 + 4; r++)
				{
					if (r < 0 || r >= e->rows) continue;
					const HqsRow row = work->row[e->at + (size_t) r];
					for (u32 s = row.a; s < row.b; s++)   // as steps: from sub-column c on, one more
					{
						int a = work->sub[s].x0 - 4 * x0, b = work->sub[s].x1 - 4 * x0;
						if (a < 0) a = 0;
						if (b > 4 * w) b = 4 * w;
						if (a >= b) continue;
						n[a >> 2] += 4 - (a & 3); n[(a >> 2) + 1] += a & 3;
						n[b >> 2] -= 4 - (b & 3); n[(b >> 2) + 1] -= b & 3;
						if (a >> 2 < lo) lo = a >> 2;
						if ((b + 3) >> 2 > hi) hi = (b + 3) >> 2;
					}
				}
			if (lo < hi)
			{
				for (int x = lo + 1; x < hi; x++) n[x] += n[x - 1];
				const int ok = spr_row(e, work->ramp + e->ramp, n, g, x0, lo, hi, y, work->k[e->who]);
				memset(n + lo, 0, (size_t) (hi - lo + 2 <= w + 2 - lo ? hi - lo + 2 : w + 2 - lo) * sizeof(int));
				if (!ok) { *bad = 1; free(job); free(n); free(g); return NULL; }
				if (lo < from) from = lo;
				if (hi > to) to = hi;
			}
			if (q + 1 != m && !work->part[q + 1].breaks) continue;
			for (int x = from; x < to; x++)
			{
				const float left = 1.0f - g[x][3] / 255.0f;
				for (int c = 0; c < 4; c++) { pic[x][c] = g[x][c] + pic[x][c] * left; g[x][c] = 0.0f; }
			}
			from = w; to = 0;
		}
		u32* o = px + (size_t) (y - y0 + 2) * (size_t) W + 2;
		for (int x = 0; x < w; x++)
		{
			u32 c[4];
			for (int j = 0; j < 4; j++) { const int v = (int) (pic[x][j] + 0.5f); c[j] = v < 0 ? 0u : v > 255 ? 255u : (u32) v; }
			o[x] = c[0] | c[1] << 8 | c[2] << 16 | c[3] << 24;
		}
	}
	free(n); free(g);
	if (p->tile)
	{
		size_t at = 0;
		while (at < all && px[at] == 0) at++;
		if (at == all) job->r.w = job->r.h = 4;   // an empty tile: nothing is drawn for it
		job->r.part = p->tile;
	}
	return job;
}

// Paints w here, or (now = 0) leaves it to spr_worker. w is used up. The last new item, or -1.
static int spr_work_go(WebGPURenderContext* ctx, SprShape* sh, SprWork* w, int now)
{
	int made = -1;
	if (!spr_work_ready(w, sh)) { g_spr.none++; sh->wait = hqs_clock + 30; spr_work_free(w); return -1; }
	if (!now)
	{
		for (int i = 0; i < w->pieces; i++)
		{
			const SprPiece* p = &w->piece[i];
			const int part = p->tile ? p->tile : p->rec.part;
			if (!spr_pending(sh, part)) spr_pend(w->a, w->b, part, (double) p->W * p->H);
		}
		spr_push(w);
		return -1;
	}
	for (int i = 0; i < w->pieces; i++)
	{
		int bad;
		SprJob* j = spr_fill(w, i, &bad);
		if (j == NULL) { sh->bad |= bad; sh->wait = hqs_clock + 30; made = -1; break; }
		made = spr_finish(ctx, sh, j);
	}
	spr_work_free(w);
	return made;
}

static int SDLCALL spr_worker(void* unused)
{
	(void) unused;
	SDL_SetCurrentThreadPriority(SDL_THREAD_PRIORITY_LOW);
	if (g_spr.path[0] != 0) spr_open_file();
	SDL_SetAtomicInt(&g_spr.opened, 1);
	SDL_LockMutex(g_spr.lock);
	while (!g_spr.stop)
	{
		SprWork* w = NULL;
		int read = -1;
		for (int q = 0; q < 2 && w == NULL; q++) if ((w = g_spr.work[q]) != NULL) g_spr.work[q] = w->next;
		if (w == NULL && g_spr.ahead_at < g_spr.ahead_n && g_spr.out_bytes < (24u << 20)) read = g_spr.ahead[g_spr.ahead_at++];
		if (w == NULL && read < 0) { SDL_WaitCondition(g_spr.todo, g_spr.lock); continue; }
		const int pieces = w != NULL ? w->pieces : 1;
		for (int i = 0; i < pieces && !g_spr.stop; i++)
		{
			SDL_UnlockMutex(g_spr.lock);
			int bad = 0;
			SprJob* j = w == NULL ? spr_read(read, 1) : w->saved >= 0 ? spr_read(w->saved, 1) : spr_fill(w, i, &bad);
			if (j == NULL && w != NULL && (j = (SprJob*) calloc(1, sizeof(SprJob))) != NULL)   // so that it is not waited for
			{
				j->r.a = w->a; j->r.b = w->b;
				j->r.part = w->piece[i].tile ? w->piece[i].tile : w->piece[i].rec.part;
				j->made = bad ? -2 : -1;
			}
			SDL_LockMutex(g_spr.lock);
			if (j == NULL) continue;
			j->next = NULL;
			*g_spr.out_end = j;
			g_spr.out_end = &j->next;
			g_spr.out_bytes += (size_t) j->r.w * (size_t) j->r.h * 4;
		}
		spr_work_free(w);
	}
	SDL_UnlockMutex(g_spr.lock);
	return 0;
}

// Once a picture: what spr_worker has finished goes into the pool, as far as the time goes.
static void spr_take(WebGPURenderContext* ctx)
{
	const Uint64 t0 = SDL_GetTicksNS();
	do
	{
		SDL_LockMutex(g_spr.lock);
		SprJob* j = g_spr.out;
		if (j != NULL)
		{
			g_spr.out = j->next;
			if (g_spr.out == NULL) g_spr.out_end = &g_spr.out;
			g_spr.out_bytes -= (size_t) j->r.w * (size_t) j->r.h * 4;
			SDL_SignalCondition(g_spr.todo);
		}
		SDL_UnlockMutex(g_spr.lock);
		if (j == NULL) break;
		const SprRec* r = &j->r;
		spr_unpend(r->a, r->b, r->part);
		SprShape* sh = spr_shape(r->a, r->b);
		if (j->made < 0)
		{
			if (sh != NULL) { sh->wait = hqs_clock + 30; if (j->made == -2) sh->bad = 1; }
			free(j);
			continue;
		}
		int have = 0;
		for (int i = sh != NULL && !j->made ? sh->first : 0; i != 0 && !have; i = g_spr.item[i - 1].next)
		{
			const SprItem* it = &g_spr.item[i - 1];
			have = it->part == r->part && it->cut == r->cut && it->x0 == r->x0 && it->y0 == r->y0 && memcmp(it->k, r->k, sizeof(it->k)) == 0;
		}
		if (have) free(j);
		else spr_finish(ctx, sh, j);
	}
	while (SDL_GetTicksNS() - t0 < SPR_TIME / 2);
	g_spr.ns += SDL_GetTicksNS() - t0;
}

// Scans the fills and strokes of a timeline shape into hqs_items from m on, as hqs_restage finds them, moved by
// (dx, dy) px. How many; 0 = it cannot be scanned.
static u32 spr_scan(WebGPURenderContext* ctx, size_t offset, size_t nv, const double kd[7], double scale, u32 m0, int who, int dx, int dy,
                    int* any_over, int* parts)
{
	double k[7];
	for (int i = 0; i < 6; i++) k[i] = 4.0 * kd[i];
	k[6] = kd[6];
	if (scan_fills == NULL) return 0;
	u32 f0 = 0, hi = scan_fill_n;
	while (f0 < hi)
	{
		const u32 mid = f0 + (hi - f0) / 2;
		if (scan_fills[mid][0] < offset) f0 = mid + 1;
		else hi = mid;
	}
	u32 f1 = f0;
	while (f1 < scan_fill_n && scan_fills[f1][0] + scan_fills[f1][1] <= offset + nv) f1++;
	u32 s0 = 0, s1 = 0;
	if (hairline_run_n != 0 && scan_stroke_paths != NULL)
	{
		hi = hairline_run_n;
		while (s0 < hi)
		{
			const u32 mid = s0 + (hi - s0) / 2;
			if (hairline_runs[mid][0] < offset) s0 = mid + 1;
			else hi = mid;
		}
		s1 = s0;
		while (s1 < hairline_run_n && hairline_runs[s1][0] + hairline_runs[s1][1] <= offset + nv) s1++;
	}
	const u32 most = (f1 - f0) + (s1 - s0);
	if (most == 0 || !spr_items((size_t) m0 + most)) return 0;
	const u32* from = (const u32*) ctx->shape_data + offset * 4;
	size_t at = 0;
	u32 m = 0, layer = 0;
	int part = 0;
	*any_over = 0;
	for (u32 f = f0, s = s0; f < f1 || s < s1; m++)
	{
		size_t vs, vn;
		int ok, over;
		if (f < f1 && (s >= s1 || scan_fills[f][0] < hairline_runs[s][0]))
		{
			const u32* d = scan_fills[f++];
			over = m != 0 && d[4] >> 16 != layer;
			layer = d[4] >> 16;
			vs = d[0] - offset; vn = d[1];
			if (vs != at || vs >= nv) return 0;
			hqs_begin(ctx);
			ok = lqs_path(scan_paths + d[2], d[3], (int) (d[4] >> 16), d[4] & 0xFFFFu, k) && hqs_fill((int) d[5]);
		}
		else
		{
			const u32* d = scan_stroke_paths[s];
			vs = hairline_runs[s][0] - offset; vn = hairline_runs[s][1];
			if (vs != at || vs >= nv) return 0;
			union { float f; u32 u; } x, y;
			x.u = d[2]; y.u = d[3];
			ok = hqs_stroke(ctx, scan_paths + d[0], d[1], x.f, y.f, lowq_scan_run_width(s, kd, scale),
			                hairline_run_flags != NULL && (hairline_run_flags[s] & 1u), d[4], k);
			over = 1;
			s++;
		}
		if (!ok) return 0;
		// No such colour slot: the alpha of the colour alone.
		HqsItem e = hqs_item(ctx, from[vs * 4 + 2], from[vs * 4 + 3], 0xFFFFFFFFu, over);
		const u32 type = e.sx & 0xFFu;
		if (!e.solid && ((type != 0x10u && type != 0x12u && type != 0x13u) || (e.sy & 0xFFFFu) >= ctx->static_gradient_count
		                 || ctx->gradient_data == NULL || ctx->uninv_mat_data == NULL)) return 0;
		if (over && m != 0) { *any_over = 1; part++; }
		if (m == 0) e.breaks = m0 != 0;
		for (int r = 0; r < e.rows && dx != 0; r++)
			for (u32 q = hqs_row[e.at + (size_t) r].a; q < hqs_row[e.at + (size_t) r].b; q++) { hqs_sub[q].x0 += 4 * dx; hqs_sub[q].x1 += 4 * dx; }
		e.y0 += 4 * dy;
		hqs_items[m0 + m] = e;
		spr_of[m0 + m][0] = who; spr_of[m0 + m][1] = part;
		at = vs + vn;
	}
	*parts = part + 1;
	return at == nv ? m : 0;
}

// One solid box with straight sides: that is one box already.
static int spr_is_plain(const HqsItem* e)
{
	if (!e->solid || e->rows == 0) return 0;
	const HqsRow f = hqs_row[e->at];
	for (int r = 0; r < e->rows; r++)
	{
		const HqsRow w = hqs_row[e->at + (size_t) r];
		if (w.b - w.a != 1 || hqs_sub[w.a].x0 != hqs_sub[f.a].x0 || hqs_sub[w.a].x1 != hqs_sub[f.a].x1) return 0;
	}
	return 1;
}

// Scans the shapes of w that are not scanned yet, until `until` (0 = all). 1 = done, 0 = later more, -1 = it cannot be painted.
static int spr_work_scan(WebGPURenderContext* ctx, SprWork* w, SprShape* sh, Uint64 until)
{
	const int frame[2] = { hqs_frame[0], hqs_frame[1] }, phase[2] = { hqs_phase[0], hqs_phase[1] };
	const double stage_o[2] = { lqs_stage_o[0], lqs_stage_o[1] };
	const int part = w->piece[0].rec.part;
	const SprEl* el = w->el;
	int done = 1;
#if HQM
	const struct HqmMask* mask = hqm_now;
	hqm_now = NULL;
#endif
	memcpy(lqs_stage_o, w->stage_o, sizeof(stage_o));
	while (w->at < w->n && done > 0)
	{
		const int i = w->at;
		double kd[7];
		int to[2], over = 0, parts = 1;
		memcpy(kd, el[i].kd, sizeof(kd));
		kd[2] += el[i].frame[0] - el[0].frame[0];
		kd[5] += el[i].frame[1] - el[0].frame[1];
		for (int c = 0; c < 6; c++) w->k[i][c] = kd[c] *= w->grow;
		for (int c = 0; c < 2; c++)
		{
			const int q = (int) lqs_rhe(4.0 * kd[2 + 3 * c] - lqs_stage_o[c]);
			to[c] = q >> 2;
			kd[2 + 3 * c] -= to[c];
			hqs_frame[c] = el[0].frame[c] + to[c];
			hqs_phase[c] = q & 3;
		}
		hqs_sub_n = hqs_row_n = 0;
		lqs_curves_none();
		const u32 m = spr_scan(ctx, el[i].offset, el[i].n, kd, el[i].scale * w->grow, 0, i, to[0], to[1], &over, &parts);
		if (m == 0) { el[i].sh->bad = 1; done = -1; break; }
		if (w->n == 1)
		{
			sh->known = 1; sh->over = over; sh->parts = parts;
			if (m == 1 && spr_is_plain(&hqs_items[0])) { sh->plain = 1; done = -1; break; }
		}
		if (!spr_work_add(ctx, w, m, i, part)) { sh->wait = hqs_clock + 30; done = -1; break; }
		w->at++;
		if (until != 0 && w->at < w->n && SDL_GetTicksNS() > until) done = 0;
	}
	if (done == 1)
	{
		SprRec* rec = &w->piece[0].rec;
		sh->known = 1;
		if (w->n > 1) { sh->over = 0; sh->parts = 1; }
		memcpy(rec->k, w->k[0], 6 * sizeof(double));
		rec->k[6] = el[0].kd[6] * w->grow; rec->k[7] = el[0].scale * w->grow;
		for (int c = 0; c < 2; c++) rec->phase[c] = w->grow == 1.0 ? el[0].phase[c] : -1;
	}
	hqs_sub_n = hqs_row_n = 0;
	memcpy(lqs_stage_o, stage_o, sizeof(stage_o));
	memcpy(hqs_frame, frame, sizeof(frame));
	memcpy(hqs_phase, phase, sizeof(phase));
#if HQM
	hqm_now = mask;
#endif
	return done;
}

// Paints the shapes el[0 .. n) as one picture, `grow` times larger: here and now, or (now = 0) spr_worker does and it comes
// some pictures later (spr_pending). The new item, or -1.
static int spr_paint(WebGPURenderContext* ctx, SprShape* sh, const SprEl* el, int n, int part, double grow, const int* clip, int now)
{
	const Uint64 t0 = SDL_GetTicksNS();
	int made = -1;
	SprWork* w = spr_work_new(sh, n, 1);
	if (w == NULL) return -1;
	w->el = (SprEl*) malloc((size_t) n * sizeof(SprEl));
	if (w->el == NULL) { spr_work_free(w); return -1; }
	memcpy(w->el, el, (size_t) n * sizeof(SprEl));
	w->grow = grow;
	memcpy(w->stage_o, lqs_stage_o, sizeof(w->stage_o));
	w->piece[0].rec.part = part;
	if (clip != NULL) { w->piece[0].clipped = 1; memcpy(w->piece[0].clip, clip, sizeof(w->piece[0].clip)); }
	sh->painted = hqs_clock;
	g_spr.orders++;
	const int r = spr_work_scan(ctx, w, sh, now ? 0 : t0 + SPR_TIME);
	if (r > 0) made = spr_work_go(ctx, sh, w, now);
	else if (r < 0) spr_work_free(w);
	else { g_spr.half = w; spr_pend(w->a, w->b, part, 0.0); }
	g_spr.ns += SDL_GetTicksNS() - t0;
	return made;
}

// Goes on with a set that took too long to scan.
static void spr_half(WebGPURenderContext* ctx)
{
	static u32 at = 0;
	SprWork* w = g_spr.half;
	if (w == NULL || at == hqs_clock || g_spr.ns >= SPR_TIME) return;
	at = hqs_clock;
	const Uint64 t0 = SDL_GetTicksNS();
	SprShape* sh = spr_shape(w->a, w->b);
	for (int i = 0; i < w->n; i++) w->el[i].sh->held = hqs_clock;   // they stay where they are
	const int r = sh != NULL ? spr_work_scan(ctx, w, sh, t0 + SPR_TIME) : -1;
	if (r != 0)
	{
		const uint64_t a = w->a, b = w->b;
		const int part = w->piece[0].rec.part;
		g_spr.half = NULL;
		g_spr.orders++;
		spr_unpend(a, b, part);
		if (r < 0) spr_work_free(w);
		else spr_work_go(ctx, sh, w, 0);
	}
	g_spr.ns += SDL_GetTicksNS() - t0;
}

// --- Drawing
extern int bbr_bar_up;   // winport/intro.inc: the loading bar is up. All of it is drawn one way, so that nothing changes look
static int spr_old(int why) { g_spr.old[why]++; return 0; }

// The box of a timeline shape in px of the target.
static int spr_box(const WebGPURenderContext* ctx, SprEl* e)
{
	SprShape* sh = e->sh;
	if (!sh->bounds)
	{
		const u32* v = (const u32*) ctx->shape_data + e->offset * 4;
		float b[4] = { INFINITY, INFINITY, -INFINITY, -INFINITY };
		for (size_t i = 0; i < e->n; i++)
		{
			float p[2];
			memcpy(p, v + i * 4, sizeof(p));
			if (!isfinite(p[0]) || !isfinite(p[1])) return 0;
			for (int c = 0; c < 2; c++) { if (p[c] < b[c]) b[c] = p[c]; if (p[c] > b[2 + c]) b[2 + c] = p[c]; }
		}
		memcpy(sh->box, b, sizeof(b));
		sh->bounds = 1;
	}
	for (int c = 0; c < 2; c++)
	{
		const double *k = e->kd + 3 * c, X = 0.5 * (sh->box[0] + sh->box[2]), Y = 0.5 * (sh->box[1] + sh->box[3]);
		const double at = k[0] * X + k[1] * Y + k[2] + e->frame[c];
		const double r = 0.5 * (fabs(k[0]) * (sh->box[2] - sh->box[0]) + fabs(k[1]) * (sh->box[3] - sh->box[1])) + 1.0;
		e->box[c] = at - r; e->box[2 + c] = at + r;
	}
	return 1;
}

// For how many pictures in a row the shape has been drawn just here.
static u32 spr_still(SprShape* sh, const SprEl* e)
{
	const double k[6] = { e->kd[0], e->kd[1], e->kd[2] + e->frame[0], e->kd[3], e->kd[4], e->kd[5] + e->frame[1] };
	int old = 0;
	for (int i = 0; i < 4; i++)
	{
		if (sh->was[i].at + 1 >= hqs_clock && sh->was[i].at != 0 && memcmp(sh->was[i].k, k, sizeof(k)) == 0)
		{
			if (sh->was[i].at != hqs_clock) { sh->was[i].at = hqs_clock; sh->was[i].still++; }
			return sh->was[i].still;
		}
		if (sh->was[i].at < sh->was[old].at) old = i;
	}
	memcpy(sh->was[old].k, k, sizeof(k));
	sh->was[old].at = hqs_clock;
	sh->was[old].still = 0;
	return 0;
}

// How well a picture painted with k fits the place of e: 0 = exactly, less than 1 = near, 2 = it is too small, 3 = too
// large, 4 = it does not show all that has to be seen.
static double spr_fit(const WebGPURenderContext* ctx, const SprEl* e, const double k[6], int w, int h, int x0, int y0, const int phase[2], int cut)
{
	double v[4];
	const double* kd = e->kd;
	spr_inverse(k, v);
	const double a = kd[0] * v[0] + kd[1] * v[2], b = kd[0] * v[1] + kd[1] * v[3];   // the sprite's px -> the stage's
	const double c = kd[3] * v[0] + kd[4] * v[2], d = kd[3] * v[1] + kd[4] * v[3];
	const double det = a * d - b * c;
	if (!(fabs(det) > 1e-9)) return 4.0;
	if (cut && ctx->offscreen_depth != 0) return 4.0;
	if (cut)
	{
		// What shows of the shape has to be in the picture.
		const double s[4] = { fmax(e->box[0], 0.0) - e->frame[0], fmax(e->box[1], 0.0) - e->frame[1],
		                      fmin(e->box[2], ctx->width) - e->frame[0], fmin(e->box[3], ctx->height) - e->frame[1] };
		for (int i = 0; i < 4; i++)
		{
			const double X = s[i & 1 ? 2 : 0] - kd[2], Y = s[i & 2 ? 3 : 1] - kd[5];
			const double x = (d * X - b * Y) / det + k[2], y = (a * Y - c * X) / det + k[5];
			if (((cut & 1) && x < x0 + 3) || ((cut & 2) && y < y0 + 3) || ((cut & 4) && x > x0 + w - 3) || ((cut & 8) && y > y0 + h - 3)) return 4.0;
		}
	}
	const double off = fmax(fmax(fabs(a - 1.0), fabs(b)), fmax(fabs(c), fabs(d - 1.0))) * (w > h ? w : h);
	// Exact is drawn at e's own place, so both have to count from the same corner. That of a 4:3 stage, a wide one and a
	// glow's layer differ: such a picture is only near, drawn by its own k, and painted again once it rests.
	const int corner = fabs(kd[2] - k[2]) < 0.5 && fabs(kd[5] - k[5]) < 0.5;
	if (off < 0.05 && corner && phase[0] == e->phase[0] && phase[1] == e->phase[1]) return 0.0;
	const double q = 0.5 * (a * a + b * b + c * c + d * d);
	const double root = sqrt(fmax(q * q - det * det, 0.0)), most = sqrt(q + root), least = sqrt(fmax(q - root, 0.0));
	if (most > SPR_GROWN) return 2.0;
	if (least < SPR_SHRUNK) return 3.0;
	return fmin(0.001 + fmax(fabs(most - 1.0), fabs(least - 1.0)), 0.999);
}

// How far the size painted with k is from that of e: 1 = the same, 2 = twice or half as large.
static double spr_off(const double kd[6], const double k[6])
{
	const double s = sqrt(fabs((kd[0] * kd[4] - kd[1] * kd[3]) / (k[0] * k[4] - k[1] * k[3])));
	return s > 1.0 ? s : 1.0 / s;
}
#define SPR_FAR (spr_soon() ? 8.0 : 1.6)   // the farthest that may stand in

// The best saved sprite, better than `than`, or -1. other (or NULL): the best of another size, or -1.
static int spr_find_saved(const WebGPURenderContext* ctx, const SprShape* sh, const SprEl* e, int part, double than, double* fit, int* other)
{
	int best = -1;
	double off = SPR_FAR;
	if (other != NULL) *other = -1;
	if (g_spr.file != 1) return -1;
	SprRec key = {0};
	key.a = sh->a; key.b = sh->b;
	SDL_LockMutex(g_spr.lock);
	for (int i = g_spr.heads[spr_head_of(&key)]; i != 0; i = g_spr.saved[i - 1].next)
	{
		const SprSaved* s = &g_spr.saved[i - 1];
		if (s->at <= 0 || s->r.a != sh->a || s->r.b != sh->b || s->r.part != part) continue;
		const double f = spr_fit(ctx, e, s->r.k, s->r.w, s->r.h, s->r.x0, s->r.y0, s->r.phase, s->r.cut);
		if (f < than) { than = f; best = i - 1; }
		if (other == NULL || (f != 2.0 && f != 3.0)) continue;
		const double g = spr_off(e->kd, s->r.k);
		if (g < off) { off = g; *other = i - 1; }
	}
	SDL_UnlockMutex(g_spr.lock);
	*fit = than;
	return best;
}

// The sprite for the shapes el[0 .. n) as they stand now, painted or read if need be: its place, or -1 with *why.
// *exact: 1 = copied 1:1, 0 = near, -1 = one of another size stands in until the right one is there.
static int spr_get(WebGPURenderContext* ctx, SprShape* sh, const SprEl* el, int n, int part, u32 still, const double box[4], int* why, int* exact)
{
	const int soon = spr_soon(), wait = hqs_clock < sh->wait;
	int near = -1, other = -1, outgrown = 0, late = spr_pending(sh, part);
	double how = 1.0, off = SPR_FAR;
	*exact = 0;
	for (int i = sh->first; i != 0; i = g_spr.item[i - 1].next)
	{
		const SprItem* it = &g_spr.item[i - 1];
		if (it->part != part) continue;
		const double f = spr_fit(ctx, el, it->k, it->w, it->h, it->x0, it->y0, it->phase, it->cut);
		if (f == 2.0) outgrown = 1;
		if (f < how) { how = f; near = i - 1; }
		if (f != 2.0 && f != 3.0) continue;
		const double g = spr_off(el->kd, it->k);
		if (g < off) { off = g; other = i - 1; }
	}
	const double w = box[2] - box[0], h = box[3] - box[1];
	const int big = w > SPR_PAGE - 8 || h > SPR_HIGH - 8;
	if (late) *why = SPR_NEW;
	if (how > 0.0 && (near < 0 || still >= 3) && !late && !wait)
	{
		double f;
		int spare = -1;
		// Nothing at all to show, and it takes a while to paint: one of another size from the file.
		const int none = near < 0 && other < 0;
		const int s = spr_find_saved(ctx, sh, el, part, near < 0 ? 1.0 : 0.0005, &f, none && soon && w * h * SPR_PX_NS > SPR_TIME ? &spare : NULL);
		if (s >= 0)
		{
			const int small = g_spr.saved[s].r.w * g_spr.saved[s].r.h < SPR_SMALL;
			const int made = none && small && g_spr.ns < SPR_TIME ? spr_load(ctx, sh, s) : -1;
			if (made >= 0) { near = made; how = f; }
			else { late = 1; *why = SPR_NEW; if (g_spr.saved[s].at > 0) spr_read_later(sh, part, s); }
		}
		else if (spare >= 0) { late = 1; *why = SPR_NEW; spr_read_later(sh, part, spare); }
	}
	if (how > 0.0 && (near < 0 || still >= 3) && !late)
	{
		const int mx = (SPR_PAGE - 8 - (int) ctx->width) / 2, my = (SPR_HIGH - 8 - (int) ctx->height) / 2;
		double px = w * h;
		int clip[4];
		if (big)
		{
			const int gx = mx > 60 ? 60 : mx, gy = my > 60 ? 60 : my;
			clip[0] = -gx - el[0].frame[0]; clip[1] = -gy - el[0].frame[1];
			clip[2] = (int) ctx->width + gx - el[0].frame[0]; clip[3] = (int) ctx->height + gy - el[0].frame[1];
			px = ((double) ctx->width + 2 * gx) * ((double) ctx->height + 2 * gy);
		}
		// Growing: painted larger at once, so that it lasts longer. Not after a new size: that is no growing.
		const double grow = near < 0 && outgrown && !soon && still < 3 && w < 1600.0 && h < 1600.0 ? 1.2 : 1.0;
		// Here only if there is nothing to show meanwhile and it is quick.
		const int now = near < 0 && other < 0 && n <= 8 && g_spr.ns + px * grow * grow * SPR_PX_NS < SPR_TIME;
		// Larger than a page: only what shows, and only when it rests.
		if (big && (n != 1 || still < 3 || mx < 8 || my < 8 || ctx->offscreen_depth != 0)) *why = SPR_BIG;
		else if (sh->seen < 2) *why = SPR_NEW;   // a picture of an animation that may never come back
		else if (wait) *why = SPR_FAST;
		else if (!now && (g_spr.half != NULL || (g_spr.orders != 0 && g_spr.ns >= SPR_TIME) || !spr_may(px))) { late = 1; *why = SPR_NEW; }
		else
		{
			if (near < 0 && !soon && sh->painted != hqs_clock)
			{
				if (hqs_clock - sh->painted >= 6) sh->fast = 0;
				else if (++sh->fast > 6) { sh->fast = 0; sh->wait = hqs_clock + 45; }
			}
			const int made = spr_paint(ctx, sh, el, n, part, grow, big ? clip : NULL, now);
			if (made >= 0) { near = made; how = grow == 1.0 ? 0.0 : 0.5; }
			else
			{
				late = spr_pending(sh, part);
				*why = sh->bad || sh->plain ? SPR_KIND : late ? SPR_NEW : SPR_FULL;
			}
		}
	}
	if (near < 0 && other >= 0 && (soon || late)) { near = other; how = -1.0; g_spr.stood++; }
	if (near < 0) return -1;
	g_spr.shelf[g_spr.item[near].page][g_spr.item[near].y / 16].used = hqs_clock;
	*exact = how == 0.0 ? 1 : how < 0.0 ? -1 : 0;
	return near;
}

// One box. k: the affine that lays the sprite's pixels on the shape (the shape's own for a 1:1 copy).
static void spr_put(WebGPURenderContext* ctx, const SprItem* it, const double* k, u32 transform_id, u32 cxform_id)
{
	static const u8 order[6] = { 0, 1, 3, 0, 3, 2 };
	double v[4];
	spr_inverse(k, v);
	u32 c[4][4], out[24];
	for (int i = 0; i < 4; i++)
	{
		const int dx = (i & 1) ? it->w - 1 : 1, dy = (i & 2) ? it->h - 1 : 1;
		const double X = it->x0 + dx - k[2], Y = it->y0 + dy - k[5];
		const float p[2] = { (float) (v[0] * X + v[1] * Y), (float) (v[2] * X + v[3] * Y) };
		memcpy(c[i], p, sizeof(p));
		c[i][2] = 1u;   // for who reads the vertices as a mesh: the colour is the word itself
		c[i][3] = (u32) (it->x + dx) | (u32) (it->y + dy) << 16;
	}
	for (int j = 0; j < 6; j++) memcpy(out + 4 * j, c[order[j]], 16);
	const u32 base = ctx->dynamic_vertex_base + ctx->dynamic_vertex_used;
	stage_dyn_verts(ctx, base, out, 6);
	ctx->dynamic_vertex_used += 6;
	filter_ext_note_draw(ctx, base, 6, transform_id);   // a filter crops to what is noted
#if HQM
	if (edge_scan_on()) hqm_bind_draw(ctx);
#endif
	const WGPURenderPipeline pipe = g_rp.pipe;
	const WGPUBindGroup group = g_rp.group[2];
	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, g_spr.pipe[ctx->mask_ref != 0]);
	wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 2, g_spr.bg[it->page], 0, NULL);
	wgpuRenderPassEncoderSetVertexBuffer(ctx->render_pass, 0, ctx->vertex_buffer, (uint64_t) base * 16, 96);
	wgpuRenderPassEncoderDraw(ctx->render_pass, 6, 1, 0, transform_id | (cxform_id << 16));
	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, pipe);
	wgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 2, group, 0, NULL);
	g_spr.drawn++;
}

#define SPR_SHOWN 40
#define SPR_TILES_AT 8                 // tiles painted from one scan
#define SPR_TILE_AT(x, y) (SPR_TILE_PART + 1000 * ((y) + 500) + (x) + 500)
static int spr_same(const double* a, const double* b)
{
	return fabs(a[0] - b[0]) < 1e-5 && fabs(a[4] - b[4]) < 1e-5 && fabs(a[1]) < 1e-9 && fabs(a[3]) < 1e-9;
}

// The tiles painted with k that cover what shows of e, and `more` px beyond the stage's sides. How many; 0 = too many, -1 = nothing shows.
static int spr_grid(const WebGPURenderContext* ctx, const SprEl* e, const double* k, const double more[4], int from[2], int to[2])
{
	const int size[2] = { (int) ctx->width, (int) ctx->height };
	for (int c = 0; c < 2; c++)
	{
		const double o = e->frame[c] + e->kd[2 + 3 * c], z = k[4 * c] / e->kd[4 * c];   // where its origin is
		const double lo = fmax(e->box[c], -more[c]) - o, hi = fmin(e->box[2 + c], size[c] + more[2 + c]) - o;
		if (hi <= lo) return -1;
		if (!(z > 0.0) || lo * z < -499.0 * SPR_TILE || hi * z > 499.0 * SPR_TILE) return 0;
		from[c] = (int) floor(lo * z / SPR_TILE); to[c] = (int) floor(hi * z / SPR_TILE);
	}
	const int n = (to[0] - from[0] + 1) * (to[1] - from[1] + 1);
	return n > SPR_SHOWN ? 0 : n;
}

// Their places in the pool. How many are missing.
static int spr_tiles_in(const SprShape* sh, const double* k, const int from[2], const int to[2], int* at)
{
	const int nx = to[0] - from[0] + 1, n = nx * (to[1] - from[1] + 1);
	int need = n;
	for (int i = 0; i < n; i++) at[i] = -1;
	for (int i = sh->first; i != 0; i = g_spr.item[i - 1].next)
	{
		const SprItem* it = &g_spr.item[i - 1];
		if (it->part < SPR_TILE_PART || !spr_same(it->k, k)) continue;
		const int x = (it->part - SPR_TILE_PART) % 1000 - 500 - from[0], y = (it->part - SPR_TILE_PART) / 1000 - 500 - from[1];
		if (x < 0 || y < 0 || x >= nx || y > to[1] - from[1] || at[y * nx + x] >= 0) continue;
		at[y * nx + x] = i - 1;
		need--;
	}
	return need;
}

// All of them lie on the shape by the same numbers: neighbours share their edge to the last bit.
static int spr_tiles_put(WebGPURenderContext* ctx, const SprEl* e, const double* k, const int from[2], const int to[2], const int* at)
{
	const int nx = to[0] - from[0] + 1, n = nx * (to[1] - from[1] + 1);
	if (!dyn_vtx_room(ctx, (u32) (6 * n))) return 0;
	for (int i = 0; i < n; i++)
	{
		SprItem it = g_spr.item[at[i]];
		g_spr.shelf[it.page][it.y / 16].used = hqs_clock;
		if (it.w <= 4) continue;
		const int X = (from[0] + i % nx) * SPR_TILE, Y = (from[1] + i / nx) * SPR_TILE;
		const int L = it.x0 + 1 > X ? it.x0 + 1 : X, T = it.y0 + 1 > Y ? it.y0 + 1 : Y;
		const int R = it.x0 + it.w - 1 < X + SPR_TILE ? it.x0 + it.w - 1 : X + SPR_TILE, B = it.y0 + it.h - 1 < Y + SPR_TILE ? it.y0 + it.h - 1 : Y + SPR_TILE;
		if (R <= L || B <= T) continue;
		it.x += L - it.x0 - 1; it.y += T - it.y0 - 1;
		it.x0 = L - 1; it.y0 = T - 1; it.w = R - L + 2; it.h = B - T + 2;
		spr_put(ctx, &it, k, e->transform_id, e->cxform_id);
	}
	g_spr.tiles++;
	return 1;
}

// A work for these tiles of a shape, with one scan for all of them; the caller sends it off. NULL = it cannot be scanned.
static SprWork* spr_tiles_work(WebGPURenderContext* ctx, SprShape* sh, const SprEl* e, const int (*tile)[2], int n)
{
	const double* kd = e->kd;
	const double k[7] = { kd[0], 0.0, 0.0, 0.0, kd[4], 0.0, kd[6] };
	const int frame[2] = { hqs_frame[0], hqs_frame[1] }, phase[2] = { hqs_phase[0], hqs_phase[1] };
	int only[4] = { 0x3FFFFFFF, 0x3FFFFFFF, -0x3FFFFFFF, -0x3FFFFFFF }, go[2], over = 0, parts = 1;
	double q[7];
	SprWork* w = spr_work_new(sh, 1, n);
	if (w == NULL) return NULL;
	memcpy(w->k[0], k, sizeof(w->k[0]));
	for (int i = 0; i < n; i++)
	{
		SprPiece* p = &w->piece[i];
		p->clipped = 1;
		p->tile = SPR_TILE_AT(tile[i][0], tile[i][1]);
		p->rec.part = p->tile;
		memcpy(p->rec.k, k, sizeof(k));
		p->rec.k[7] = e->scale;
		p->rec.phase[0] = p->rec.phase[1] = -1;
		for (int c = 0; c < 2; c++)
		{
			p->clip[c] = tile[i][c] * SPR_TILE - 2; p->clip[2 + c] = (tile[i][c] + 1) * SPR_TILE + 2;
			if (p->clip[c] < only[c]) only[c] = p->clip[c];
			if (p->clip[2 + c] > only[2 + c]) only[2 + c] = p->clip[2 + c];
		}
	}
#if HQM
	const struct HqmMask* mask = hqm_now;
	hqm_now = NULL;
#endif
	memcpy(q, k, sizeof(q));
	for (int c = 0; c < 2; c++)
	{
		const int s = (int) lqs_rhe(-lqs_stage_o[c]);
		go[c] = s >> 2;
		q[2 + 3 * c] = -go[c];
		hqs_frame[c] = go[c]; hqs_phase[c] = s & 3;
	}
	hqs_sub_n = hqs_row_n = 0;
	lqs_curves_none();
	for (int c = 0; c < 4; c++) spr_only[c] = 4 * (only[c] - go[c & 1]) + (c < 2 ? -16 : 16);   // the scan leaves out the rest
	spr_only_on = 1;
	const u32 m = spr_scan(ctx, e->offset, e->n, q, e->scale, 0, 0, go[0], go[1], &over, &parts);
	spr_only_on = 0;
	int ok = m != 0;
	if (!ok) sh->bad = 1;
	else
	{
		sh->known = 1; sh->over = over; sh->parts = parts;
		if (!spr_work_add(ctx, w, m, 0, -1)) { ok = 0; sh->wait = hqs_clock + 30; }
	}
	hqs_sub_n = hqs_row_n = 0;
	memcpy(hqs_frame, frame, sizeof(frame));
	memcpy(hqs_phase, phase, sizeof(phase));
#if HQM
	hqm_now = mask;
#endif
	if (ok) return w;
	spr_work_free(w);
	return NULL;
}

// Asks for the tiles that are not there: from the file, or painted.
static void spr_tiles_order(WebGPURenderContext* ctx, SprShape* sh, const SprEl* e, const int from[2], const int to[2], const int* at)
{
	const int nx = to[0] - from[0] + 1, n = nx * (to[1] - from[1] + 1);
	int tile[SPR_TILES_AT][2], m = 0;
	for (int i = 0; i < n && m < SPR_TILES_AT; i++)
	{
		const int x = from[0] + i % nx, y = from[1] + i / nx, part = SPR_TILE_AT(x, y);
		if (at[i] >= 0 || spr_pending(sh, part)) continue;
		int s = -1;
		if (g_spr.file == 1)
		{
			SprRec key = {0};
			key.a = sh->a; key.b = sh->b;
			SDL_LockMutex(g_spr.lock);
			for (int j = g_spr.heads[spr_head_of(&key)]; j != 0 && s < 0; j = g_spr.saved[j - 1].next)
			{
				const SprSaved* v = &g_spr.saved[j - 1];
				if (v->at > 0 && v->r.a == sh->a && v->r.b == sh->b && v->r.part == part && spr_same(v->r.k, e->kd)) s = j - 1;
			}
			SDL_UnlockMutex(g_spr.lock);
		}
		if (s >= 0) { spr_read_later(sh, part, s); continue; }
		tile[m][0] = x; tile[m++][1] = y;
	}
	if (m == 0 || g_spr.half != NULL || (g_spr.orders != 0 && g_spr.ns >= SPR_TIME) || !spr_may((double) m * SPR_TILE * SPR_TILE)) return;
	const Uint64 t0 = SDL_GetTicksNS();
	g_spr.orders++;
	SprWork* w = spr_tiles_work(ctx, sh, e, (const int (*)[2]) tile, m);
	if (w != NULL) spr_work_go(ctx, sh, w, 0);
	g_spr.ns += SDL_GetTicksNS() - t0;
}

// A shape larger than a page, moved along: a grid of tiles that starts at the shape's own origin, so that they stay good
// wherever it goes. Until all that show are there: those of another size, if they cover it, else 0.
static int spr_tiles(WebGPURenderContext* ctx, SprShape* sh, const SprEl* e, u32 still)
{
	static const double edge[4] = { 1.0, 1.0, 1.0, 1.0 }, none[4] = { 0.0, 0.0, 0.0, 0.0 };
	const double* kd = e->kd;
	const int soon = spr_soon();
	int from[2], to[2], at[SPR_SHOWN], drawn = 0;
	if (ctx->offscreen_depth != 0 || kd[1] != 0.0 || kd[3] != 0.0 || kd[0] == 0.0 || kd[4] == 0.0) return 0;
	if (e->times < 0.999f && (!sh->known || sh->over)) return 0;
	const int same = sh->tiled[0] == kd[0] && sh->tiled[1] == kd[4];
	if (!same) { sh->tiled[0] = kd[0]; sh->tiled[1] = kd[4]; sh->tiled_at = hqs_clock; if (!soon) return 0; }   // it grows
	const double org[2] = { e->frame[0] + kd[2], e->frame[1] + kd[5] }, went[2] = { org[0] - sh->org[0], org[1] - sh->org[1] };
	memcpy(sh->org, org, sizeof(org));
	const int n = spr_grid(ctx, e, kd, edge, from, to);
	if (n < 0) return 1;   // nothing of it shows
	if (n == 0) return 0;
	if (spr_tiles_in(sh, kd, from, to, at) == 0)
	{
		const double k[6] = { kd[0], 0.0, 0.0, 0.0, kd[4], 0.0 };
		if (!spr_tiles_put(ctx, e, k, from, to, at)) return 0;
		// It moves: the tiles that come into sight next.
		const double more[4] = { went[0] > 0.0 ? 400.0 : 1.0, went[1] > 0.0 ? 400.0 : 1.0, went[0] < 0.0 ? 400.0 : 1.0, went[1] < 0.0 ? 400.0 : 1.0 };
		if (same && hqs_clock >= sh->wait && (went[0] != 0.0 || went[1] != 0.0) && spr_grid(ctx, e, kd, more, from, to) > 0
		    && spr_tiles_in(sh, kd, from, to, at) != 0) spr_tiles_order(ctx, sh, e, from, to, at);
		return 1;
	}
	if (soon)
	{
		// Of the sizes that are in the pool, the nearest that covers all that shows.
		const double* best = NULL;
		double off = 8.0, last = 0.0;
		int f[2], t[2], in[SPR_SHOWN];
		for (int i = sh->first; i != 0; i = g_spr.item[i - 1].next)
		{
			const SprItem* it = &g_spr.item[i - 1];
			if (it->part < SPR_TILE_PART || it->k[0] == last || spr_same(it->k, kd)) continue;
			last = it->k[0];
			const double g = spr_off(kd, it->k);
			if (g < off && spr_grid(ctx, e, it->k, none, f, t) > 0 && spr_tiles_in(sh, it->k, f, t, in) == 0) { off = g; best = it->k; }
		}
		if (best != NULL)
		{
			double k[6];
			memcpy(k, best, sizeof(k));
			spr_grid(ctx, e, k, none, f, t);
			spr_tiles_in(sh, k, f, t, in);
			drawn = spr_tiles_put(ctx, e, k, f, t, in);
			g_spr.stood += (u32) drawn;
		}
	}
	// At rest what shows is painted as one (spr_get), if a page holds it: then no tiles are needed.
	const int whole = still >= 3 && ctx->width <= SPR_PAGE - 24 && ctx->height <= SPR_HIGH - 24;
	if (same && !whole && hqs_clock >= sh->wait && (!drawn || hqs_clock - sh->tiled_at >= 4)) spr_tiles_order(ctx, sh, e, from, to, at);
	return drawn;
}

// Draws the shapes el[0 .. n), which sh stands for, as one box (or one for each layer of paint). 0 = not.
static int spr_set(WebGPURenderContext* ctx, SprShape* sh, SprEl* el, int n)
{
	int why = SPR_FULL, exact[SPR_PARTS], at[SPR_PARTS];
	if (g_spr.log && (sh->bad || sh->plain)) { static int q; if (q++ < 30) fprintf(stderr, "[kind] set: bad %d plain %d, %zu corners\n", sh->bad, sh->plain, el[0].n); }
	if (sh->bad || sh->plain) return n == 1 ? spr_old(SPR_KIND) : 0;
	if (sh->seen_at != hqs_clock) { sh->seen_at = hqs_clock; sh->seen++; }
	const u32 still = spr_still(sh, el);
	double box[4];
	memcpy(box, el[0].box, sizeof(box));
	for (int i = 1; i < n; i++)
		for (int c = 0; c < 2; c++) { box[c] = fmin(box[c], el[i].box[c]); box[2 + c] = fmax(box[2 + c], el[i].box[2 + c]); }
	const int fades = n == 1 && el[0].times < 0.999f;
	int parts = 1, split = fades && sh->known && sh->over;
	if (!split)
	{
		at[0] = spr_get(ctx, sh, el, n, -1, still, box, &why, &exact[0]);
		if ((at[0] < 0 || exact[0] < 0) && n == 1 && (box[2] - box[0] > SPR_PAGE - 8 || box[3] - box[1] > SPR_HIGH - 8)
		    && spr_tiles(ctx, sh, el, still)) return 1;
		if (at[0] < 0) return n == 1 ? spr_old(why) : 0;
		split = fades && sh->over;
	}
	if (split)
	{
		// Every paint fades by itself, what lies under it shows through.
		parts = sh->parts;
		if (parts > SPR_PARTS) return spr_old(SPR_COLOUR);
		for (int p = 0; p < parts; p++)
			if ((at[p] = spr_get(ctx, sh, el, 1, p, still, box, &why, &exact[p])) < 0) return spr_old(why);
	}
	if (!dyn_vtx_room(ctx, (u32) (6 * parts))) return n == 1 ? spr_old(SPR_FULL) : 0;
	for (int p = 0; p < parts; p++)
	{
		const SprItem* it = &g_spr.item[at[p]];
		spr_put(ctx, it, exact[p] > 0 ? el[0].kd : it->k, el[0].transform_id, el[0].cxform_id);
	}
	if (n > 1) { g_spr.whole++; g_spr.inside += (u32) n; }
	return 1;
}

// The old way, for a shape that has waited: what render_webgpu_draw_shape does after hqs_flush.
static void spr_plain_draw(WebGPURenderContext* ctx, const SprEl* e)
{
	const size_t range = e->offset;
	size_t offset = range, n = e->n;
	hqs_restage(ctx, range, &n, &offset, e->transform_id, e->cxform_id);
	if (n == 0) return;
	if (offset == range && hairline_run_n != 0) offset = hairline_restage(ctx, offset, n, e->transform_id);
	filter_ext_note_draw(ctx, offset, n, e->transform_id);
#if HQM
	if (edge_scan_on() && !hqm_is_cut(ctx, offset, n)) hqm_bind_draw(ctx);
#endif
	wgpuRenderPassEncoderSetVertexBuffer(ctx->render_pass, 0, ctx->vertex_buffer, (uint64_t) offset * 16, (uint64_t) n * 16);
#if OVER_ON
	if (over_draw(ctx, offset, n, e->transform_id, e->cxform_id)) return;
#endif
#if FILL_PREMUL
	const u32* v = offset >= ctx->dynamic_vertex_base
	               ? (ctx->dyn_vtx_staging != NULL ? ctx->dyn_vtx_staging + (offset - ctx->dynamic_vertex_base) * 4 : NULL)
	               : (const u32*) ctx->shape_data + offset * 4;
	const int premul = fill_premul_bind(ctx, v, n);
#endif
#if SMALL
	const WGPURenderPipeline big = premul ? NULL : small_bind(ctx, v, n, ctx->dyn_vtx_staging,
		ctx->dynamic_vertex_used, ctx->dynamic_vertex_base, e->cxform_id);
#endif
	wgpuRenderPassEncoderDraw(ctx->render_pass, (u32) n, 1, 0, e->transform_id | (e->cxform_id << 16));
#if SMALL
	if (big != NULL) wgpuRenderPassEncoderSetPipeline(ctx->render_pass, big);
#endif
#if FILL_PREMUL
	if (premul) restore_draw_pipeline(ctx);
#endif
}

// Whether b has stood in the same place beside a for some pictures; *id names the two and that place.
static int spr_linked(const SprEl* a, const SprEl* b, uint64_t* id)
{
	const uint64_t what[4] = { a->offset, a->n, b->offset, b->n };
	const uint64_t key = spr_mix(5, what, sizeof(what)) | 1;
	double v[4], r[6];
	spr_inverse(a->kd, v);
	const double x = b->kd[2] + b->frame[0] - a->kd[2] - a->frame[0], y = b->kd[5] + b->frame[1] - a->kd[5] - a->frame[1];
	r[0] = v[0] * b->kd[0] + v[1] * b->kd[3]; r[1] = v[0] * b->kd[1] + v[1] * b->kd[4]; r[2] = v[0] * x + v[1] * y;
	r[3] = v[2] * b->kd[0] + v[3] * b->kd[3]; r[4] = v[2] * b->kd[1] + v[3] * b->kd[4]; r[5] = v[2] * x + v[3] * y;
	u32 j = (u32) (key >> 30) & (SPR_LINKS - 1);
	SprLink* old = NULL;
	for (int i = 0; i < 8; i++, j = (j + 1) & (SPR_LINKS - 1))
	{
		SprLink* l = &g_spr.link[j];
		if (l->set && l->key == key)
		{
			int same = 1;
			for (int c = 0; c < 6 && same; c++) same = fabs(l->r[c] - r[c]) < (c % 3 == 2 ? 0.3 : 3.0e-5);   // twips
			if (same)
			{
				if (l->at != hqs_clock) { l->still = l->at + 1 == hqs_clock ? l->still + 1 : 0; l->at = hqs_clock; }
				*id = l->id;
				return l->still >= 3 ? (spr_is_known(l->id, 1), 1) : spr_is_known(l->id, 0);
			}
		}
		if (old == NULL || (old->set && (!l->set || l->at < old->at))) old = l;
	}
	old->set = 1; old->key = key; old->at = hqs_clock; old->still = 0;
	for (int c = 0; c < 6; c++) old->r[c] = c % 3 == 2 ? rint(r[c] * 4.0) / 4.0 : rint(r[c] * 65536.0) / 65536.0;
	old->id = spr_mix(key, old->r, sizeof(old->r)) | 1;
	*id = old->id;
	return spr_is_known(old->id, 0);
}

// A set was painted: its links and its members go into the file, so that the build can paint it ahead (tools/paint_list.py).
#define SPR_MEMBER 20                  // words of a member: offset, corners, affine with its place on the stage, two scales
static void spr_save_set(SprShape* sh, const SprEl* el, int n, const uint64_t* ids)
{
	static u32 o[SPR_SET * SPR_MEMBER];
	SprRec r;
	memset(&r, 0, sizeof(r));
	r.kind = 2; r.w = 2 * (n - 1); r.h = 1;
	spr_save(&r, (const u32*) ids);
	for (int i = 0; i < n; i++)
	{
		const uint64_t what[2] = { el[i].offset, el[i].sh->b };
		double k[8];
		memcpy(k, el[i].kd, 7 * sizeof(double));
		k[2] += el[i].frame[0]; k[5] += el[i].frame[1]; k[7] = el[i].scale;
		memcpy(o + i * SPR_MEMBER, what, sizeof(what));
		memcpy(o + i * SPR_MEMBER + 4, k, sizeof(k));
	}
	memset(&r, 0, sizeof(r));
	r.kind = 3; r.a = sh->a; r.b = sh->b; r.w = SPR_MEMBER; r.h = n;
	spr_save(&r, o);
	sh->linked = 1;
}

// Draws what waits. Before anything else is drawn or changed: every other render_webgpu_* function begins with it.
static void spr_sync(WebGPURenderContext* ctx)
{
	const int n = g_spr.wait_n;
	if (n == 0 || g_spr.busy) return;
	g_spr.wait_n = 0;
	if (!ctx->renderer_ok || ctx->render_pass == NULL) return;
	g_spr.busy = 1;
	const int frame[2] = { hqs_frame[0], hqs_frame[1] }, phase[2] = { hqs_phase[0], hqs_phase[1] };
	static uint64_t ids[SPR_WAIT];
	SprEl* el = g_spr.wait;
	spr_half(ctx);
	for (int a = 0, b; a < n; a = b)
	{
		// As many as stand still beside each other.
		double box[4], area = 0.0;
		memcpy(box, el[a].box, sizeof(box));
		area = (box[2] - box[0]) * (box[3] - box[1]);
		for (b = a + 1; b < n && b - a < SPR_SET; b++)
		{
			const SprEl *p = &el[b - 1], *q = &el[b];
			const int linked = spr_linked(p, q, &ids[b]);
			if (!linked || p->sh->bad || q->sh->bad || p->times < 0.999f || q->times < 0.999f) break;
			if (p->cxform_id != q->cxform_id && memcmp(spr_cxform(ctx, p->cxform_id), spr_cxform(ctx, q->cxform_id), 80) != 0) break;
			double u[4];
			for (int c = 0; c < 2; c++) { u[c] = fmin(box[c], q->box[c]); u[2 + c] = fmax(box[2 + c], q->box[2 + c]); }
			const double w = u[2] - u[0], h = u[3] - u[1];
			area += (q->box[2] - q->box[0]) * (q->box[3] - q->box[1]);
			if (w > SPR_PAGE - 8 || h > SPR_HIGH - 8 || w * h > 4.0 * area + 65536.0) break;
			memcpy(box, u, sizeof(box));
		}
		// The links after the first break count on, too.
		int done = 0;
		if (b - a > 1)
		{
			const uint64_t first[2] = { el[a].offset, el[a].n };
			const uint64_t h = spr_mix(spr_mix(9, first, sizeof(first)), ids + a + 1, (size_t) (b - a - 1) * 8);
			SprShape* sh = spr_shape(h, (uint64_t) (b - a) | 3ull << 40);   // 1ull before the cop changed
			if (sh != NULL)
			{
				done = spr_set(ctx, sh, el + a, b - a);
				if (sh->known && !sh->linked && !sh->bad && g_spr.file == 1) spr_save_set(sh, el + a, b - a, ids + a + 1);
			}
		}
		for (int i = a; i < b && !done; i++) if (!spr_set(ctx, el[i].sh, &el[i], 1)) spr_plain_draw(ctx, &el[i]);
	}
	memcpy(hqs_frame, frame, sizeof(frame));
	memcpy(hqs_phase, phase, sizeof(phase));
	g_spr.busy = 0;
}

static void spr_say(void)
{
	const Uint64 now = SDL_GetTicksNS();
	if (now - g_spr.said < 1000000000ull) return;
	g_spr.said = now;
	const u32* o = g_spr.old;
	fprintf(stderr, "sprites: longest %.1f ms, another size stood in %u, waiting %d; painted %u, from the file %u, drawn %u (%u of them whole objects, %u shapes); old way: own drawing %u, layer %u, mask %u, blend %u, colour %u, kind %u, too big %u (in tiles %u), new %u, changes too fast %u, no room %u\n",
	        (double) g_spr.longest / 1.0e6, g_spr.stood, g_spr.pend_n, g_spr.painted, g_spr.loaded, g_spr.drawn, g_spr.whole, g_spr.inside, o[SPR_DYNAMIC], o[SPR_LAYER], o[SPR_MASK], o[SPR_BLEND],
	        o[SPR_COLOUR], o[SPR_KIND], o[SPR_BIG], g_spr.tiles, o[SPR_NEW], o[SPR_FAST], o[SPR_FULL]);
	g_spr.painted = g_spr.loaded = g_spr.drawn = g_spr.whole = g_spr.inside = g_spr.tiles = g_spr.stood = 0;
	g_spr.longest = 0;
	memset(g_spr.old, 0, sizeof(g_spr.old));
}

// BBR_PAINT=<list>: paints every shape in the list at this size of the stage, into the file, and ends the program. This is
// how the build makes sprites-start.bin from the player's own game (tools/paint_start.py). The list, winport/pictures.txt,
// holds only numbers, for a stage 1080 px high: which shape, how large. S: a whole shape or one paint of it; C: only what
// shows of it; T: a shape larger than a page, in tiles; K: links between shapes that belong together; G: such a set, painted
// as one: its two numbers, how many, then for each where, corners, affine, scale.
// It ends with "paint: <painted> of <wanted> for <w> x <h>": paint_start.py stops the build unless the two are the same.
// What can have no picture at this size (g_spr.none, plain boxes) is not wanted: at 1080 px 29 shapes are wider than a page.
static int spr_bake_tiles(WebGPURenderContext* ctx, SprShape* sh, const SprEl* e, const double area[4])
{
	int from[2], to[2], made = 0;
	for (int c = 0; c < 2; c++)
	{
		from[c] = (int) floor(area[c] / SPR_TILE); to[c] = (int) ceil(area[2 + c] / SPR_TILE) - 1;
		if (from[c] < -499 || to[c] > 499 || to[c] < from[c]) return 0;
	}
	const int n = (to[0] - from[0] + 1) * (to[1] - from[1] + 1);
	int (*tile)[2] = malloc((size_t) n * sizeof(*tile));
	if (tile == NULL) return 0;
	for (int i = 0; i < n; i++) { tile[i][0] = from[0] + i % (to[0] - from[0] + 1); tile[i][1] = from[1] + i / (to[0] - from[0] + 1); }
	SprWork* w = spr_tiles_work(ctx, sh, e, (const int (*)[2]) tile, n);
	free(tile);
	if (w != NULL) made = spr_work_go(ctx, sh, w, 1) >= 0;
	return made;
}

// Where a listed shape stands: whole pixels and what is left, as hqs_affine parts them.
static void spr_bake_place(SprEl* e)
{
	for (int c = 0; c < 2; c++)
	{
		const int q = (int) lqs_rhe(4.0 * e->kd[2 + 3 * c] - lqs_stage_o[c]);
		e->frame[c] = q >> 2; e->phase[c] = q & 3;
		e->kd[2 + 3 * c] -= e->frame[c];
	}
}

static void spr_bake(WebGPURenderContext* ctx, const char* list)
{
	static char line[1 << 18];   // a set of 512 shapes
	int lines = 0, made = 0, left = 0;
	unsigned long long sum = 0;
	FILE* f = g_spr.file == 1 ? fopen(list, "r") : NULL;
	const double z = ctx->height / 1080.0;
	g_spr.none = 0;
#if HQM
	hqm_now = NULL;
#endif
	if (f == NULL || fgets(line, sizeof(line), f) == NULL || sscanf(line, "pictures %llx", &sum) != 1 || sum != g_spr.list_sum)
	{
		fprintf(stderr, "paint: %s (this game: %llx)\n", f == NULL ? "a file cannot be opened" : "the list is for other game data", (unsigned long long) g_spr.list_sum);
		fflush(stderr);
		_Exit(3);
	}
	while (fgets(line, sizeof(line), f) != NULL)
	{
		char* p = line + 1;
		const char kind = line[0];
		if (kind == 'K')
		{
			uint64_t id[SPR_SET];
			int n = 0;
			for (char* q; n < SPR_SET && (id[n] = strtoull(p, &q, 16)) != 0; p = q) n++;
			SprRec r;
			memset(&r, 0, sizeof(r));
			r.kind = 2; r.w = 2 * n; r.h = 1;
			if (n != 0) spr_save(&r, (const u32*) id);
			continue;
		}
		if (kind != 'S' && kind != 'C' && kind != 'T' && kind != 'G') continue;
		lines++;
		SDL_LockMutex(g_spr.lock);
		const int full = g_spr.end > (140ll << 20);   // room is left for what a play adds
		SDL_UnlockMutex(g_spr.lock);
		if (full) { left++; continue; }
		if (kind == 'G')
		{
			static SprEl el[SPR_SET];
			const uint64_t a = strtoull(p, &p, 10), b = strtoull(p, &p, 10);
			const int n = (int) strtol(p, &p, 10);
			SprShape* sh = n > 1 && n <= SPR_SET ? spr_shape(a, b) : NULL;
			int ok = sh != NULL && !sh->bad;
			memset(el, 0, sizeof(el));
			for (int i = 0; i < n && ok; i++)
			{
				const uint64_t at = strtoull(p, &p, 10), nv = strtoull(p, &p, 10);
				for (int c = 0; c < 7; c++) el[i].kd[c] = strtod(p, &p) * z;
				el[i].scale = strtod(p, &p) * z;
				el[i].offset = (size_t) at; el[i].n = (size_t) (nv & 0xFFFFFFFFu);
				el[i].times = 1.0f;
				spr_bake_place(&el[i]);
				ok = at + el[i].n <= ctx->shape_data_size / 16 && (el[i].sh = spr_shape(at, nv)) != NULL && !el[i].sh->bad;
			}
			if (ok) made += spr_paint(ctx, sh, el, n, -1, 1.0, NULL, 1) >= 0;
			continue;
		}
		SprEl e;
		memset(&e, 0, sizeof(e));
		double area[4] = {0};
		const uint64_t a = strtoull(p, &p, 10), b = strtoull(p, &p, 10);
		const int part = (int) strtol(p, &p, 10);
		for (int c = 0; c < 7; c++) e.kd[c] = strtod(p, &p) * z;
		e.scale = strtod(p, &p) * z;
		if (kind != 'S') for (int c = 0; c < 4; c++) area[c] = strtod(p, &p) * z;
		e.offset = (size_t) a; e.n = (size_t) (b & 0xFFFFFFFFu);   // above: what tells a changed shape from its older painting
		e.times = 1.0f;
		if (a + e.n > ctx->shape_data_size / 16 || (e.sh = spr_shape(a, b)) == NULL || e.sh->bad) continue;
		if (e.sh->plain) { g_spr.none++; continue; }
		spr_bake_place(&e);
		if (!spr_box(ctx, &e)) continue;
		const int big = e.box[2] - e.box[0] > SPR_PAGE - 8 || e.box[3] - e.box[1] > SPR_HIGH - 8;
		const int clip[4] = { (int) floor(area[0]) - e.frame[0], (int) floor(area[1]) - e.frame[1],
		                      (int) ceil(area[2]) - e.frame[0], (int) ceil(area[3]) - e.frame[1] };
		if (kind == 'T' && big) made += spr_bake_tiles(ctx, e.sh, &e, area) > 0;
		else made += spr_paint(ctx, e.sh, &e, 1, part, 1.0, kind == 'C' && big ? clip : NULL, 1) >= 0;
		if (e.sh->plain) g_spr.none++;   // found out just now
	}
	fclose(f);
	spr_close();   // what waits is written
	made = made > g_spr.lost ? made - g_spr.lost : 0;
	fprintf(stderr, "paint: %d of %d for %d x %d", made, lines - g_spr.none, (int) ctx->width, (int) ctx->height);
	if (left != 0) fprintf(stderr, ", %d left out because the picture file passed 140 MB", left);
	if (g_spr.lost != 0) fprintf(stderr, ", %d not written to the picture file (is the disk full?)", g_spr.lost);
	if (g_spr.none != 0) fprintf(stderr, ", %d more are too large for one picture at this size", g_spr.none);
	fprintf(stderr, "\n");
	fflush(stderr);
	_Exit(0);
}

// The start, or a new size of the stage. At the start what the file has for it is asked for, up to 3/4 of the pool; if it has
// nothing for this size, what it has for the nearest one: that stands in. After that each picture is asked for when it shows.
static void spr_ahead(WebGPURenderContext* ctx)
{
	g_spr.stage[0] = (int) ctx->width; g_spr.stage[1] = (int) ctx->height;
	const char* list = getenv("BBR_PAINT");
	if (list != NULL && list[0] != 0) { g_spr.bake = 1; spr_bake(ctx, list); }
	if (g_spr.file != 1 || !g_spr.fill) return;
	g_spr.fill = 0;
	const size_t most = (size_t) g_spr.pages * SPR_PAGE * SPR_HIGH / 4 * 3;
	size_t px = 0;
	int size[2] = { 0, 0 }, n = 0;
	double off = 1.0e9;
	int* to = (int*) malloc(((size_t) g_spr.saved_n + 1) * sizeof(int));
	if (to == NULL) return;
	SDL_LockMutex(g_spr.lock);
	for (int i = 0; i < g_spr.saved_n; i++)
	{
		const SprSaved* s = &g_spr.saved[i];
		if (s->at <= 0 || s->r.stage[0] <= 0 || s->r.stage[1] <= 0) continue;
		const double d = fabs(log((double) s->r.stage[1] / ctx->height)) + fabs(log((double) s->r.stage[0] / ctx->width));
		if (d < off) { off = d; size[0] = s->r.stage[0]; size[1] = s->r.stage[1]; }
	}
	for (int i = 0; i < g_spr.saved_n && px < most; i++)
	{
		const SprSaved* s = &g_spr.saved[i];
		if (s->at <= 0 || s->r.stage[0] != size[0] || s->r.stage[1] != size[1]) continue;
		to[n++] = i;
		px += (size_t) s->r.w * (size_t) s->r.h;
	}
	free(g_spr.ahead);
	g_spr.ahead = to; g_spr.ahead_n = n; g_spr.ahead_at = 0;
	SDL_SignalCondition(g_spr.todo);
	SDL_UnlockMutex(g_spr.lock);
}

#if HQM
// A mask of another shape cuts a sprite, too, by its coverage texture. That is made for each new mask, so only one that
// has stood still for some pictures is taken.
static int spr_mask_still(const uint64_t key[2])
{
	static struct { uint64_t key[2]; u32 at, still; } was[64];
	int old = 0;
	for (int i = 0; i < 64; i++)
	{
		if (was[i].key[0] == key[0] && was[i].key[1] == key[1])
		{
			if (was[i].at != hqs_clock) { was[i].still = was[i].at + 1 == hqs_clock ? was[i].still + 1 : 0; was[i].at = hqs_clock; }
			return was[i].still >= 3;
		}
		if (was[i].at < was[old].at) old = i;
	}
	memcpy(was[old].key, key, sizeof(was[old].key));
	was[old].at = hqs_clock; was[old].still = 0;
	return 0;
}
#endif

// Whether the open pass can take a sprite now: -1, or why not.
static int spr_state(WebGPURenderContext* ctx)
{
	if (turned_layer_open() || g_cnt.ctx != NULL) return SPR_LAYER;
#if HQM
	if (hqm_collecting) return SPR_MASK;
	if (hqm_now != NULL)
	{
		// A box is a simple mask: its edges come from the coverage texture.
		static uint64_t key[2]; static int box = 0;
		const HqmMask* m = hqm_now;
		if (memcmp(key, m->key, sizeof(key)) != 0)
		{
			memcpy(key, m->key, sizeof(key));
			box = m->y1 > m->y0;
			for (int r = 0; r < m->y1 - m->y0 && box; r++)
			{
				const int* f = m->iv[m->row[0]];
				const int* q = m->iv[m->row[r]];
				box = m->row[r + 1] - m->row[r] == 1 && q[0] == f[0] && q[1] == f[1];
			}
		}
		// After a new size every mask is new, and the old way would scan all that is inside: the sprites stay.
		if (!box && !spr_mask_still(m->key) && hqs_clock - g_spr.size_at >= 6) return SPR_MASK;
	}
#endif
	if (ctx->mask_capture_depth > 0) return SPR_MASK;
	if (g_rp.pass != ctx->render_pass || g_over_kind != 1 || g_rp.pipe != (ctx->mask_ref != 0 ? ctx->stencil_test_pipeline : ctx->render_pipeline)) return SPR_BLEND;
	return -1;
}

static int spr_begin(WebGPURenderContext* ctx)
{
	if (g_spr.on <= 0 || ctx->shape_data == NULL) return 0;
	if (g_spr.log) spr_say();
	if (g_spr.data != ctx->shape_data || g_spr.data_size != ctx->shape_data_size)
	{
		if (g_spr.clock == hqs_clock) return 0;   // what this picture has drawn stays where it is until the next one
		const int on = g_spr.on;
		spr_close();
		g_spr.on = on;
		spr_clear();
		g_spr.data = ctx->shape_data; g_spr.data_size = ctx->shape_data_size;
		spr_open(ctx);
	}
	if (g_spr.on <= 0) return 0;
	if (g_spr.clock != hqs_clock)
	{
		g_spr.clock = hqs_clock;
		if (g_spr.ns > g_spr.longest) g_spr.longest = g_spr.ns;
		g_spr.ns = 0; g_spr.orders = 0;
		if (g_spr.file == 2)
		{
			const char* list = getenv("BBR_PAINT");
			while (list != NULL && list[0] != 0 && !SDL_GetAtomicInt(&g_spr.opened)) SDL_Delay(1);
			if (SDL_GetAtomicInt(&g_spr.opened)) spr_opened();
		}
		if (!turned_layer_open() && (g_spr.size[0] != (int) ctx->width || g_spr.size[1] != (int) ctx->height))
		{
			g_spr.size[0] = (int) ctx->width; g_spr.size[1] = (int) ctx->height;
			g_spr.size_at = hqs_clock;
			spr_drop();
		}
		spr_take(ctx);
	}
	return 1;
}

// Whether hqs_affine has taken the frame off. What stays is where the stage starts: 150 px in fullscreen, for the bars.
static int spr_near(const double kd[7])
{
	return fabs(kd[2] - 0.25 * lqs_stage_o[0]) < 8.0 && fabs(kd[5] - 0.25 * lqs_stage_o[1]) < 8.0;
}

// While a mask is open hqs_on() is 1 and the frame stays in the numbers, for shapes cut by hand. A sprite is painted
// whole and the mask cuts it when it is drawn, so measuring and painting go as if none were open.
static int spr_affine(const WebGPURenderContext* ctx, u32 transform_id, double kd[7], double k[7], double* scale)
{
#if HQM
	const struct HqmMask* m = hqm_now;
	hqm_now = NULL;
#endif
	const int ok = hqs_affine(ctx, transform_id, kd, k, scale);
#if HQM
	hqm_now = m;
#endif
	return ok;
}

// 1 = the timeline shape is taken; spr_sync draws it.
static int spr_draw(WebGPURenderContext* ctx, size_t offset, size_t num_verts, u32 transform_id, u32 cxform_id)
{
	if (num_verts == 0 || g_spr.busy || !spr_begin(ctx)) { spr_sync(ctx); return 0; }
	int why = offset >= ctx->dynamic_vertex_base ? SPR_DYNAMIC : spr_state(ctx);
	SprEl e;
	memset(&e, 0, sizeof(e));
	if (why < 0)
	{
		double k[7];
		const float *t = &hairline_xform[(size_t) transform_id * 16], *cx = spr_cxform(ctx, cxform_id);
		if (cx == NULL || cx[19] != 0.0f || !(cx[15] >= 0.0f && cx[15] <= 1.0f)) why = SPR_COLOUR;
		else if (g_spr.log && t[15] != 1.0f) { static int q; if (q++ < 9) fprintf(stderr, "[kind] divided %g\n", t[15]); why = SPR_KIND; }
		else if (g_spr.log && t[11] == 1.0f) { static int q; if (q++ < 9) fprintf(stderr, "[kind] snapped, layer %d\n", ctx->offscreen_depth); why = SPR_KIND; }
		else if (t[15] != 1.0f || t[11] == 1.0f || !spr_affine(ctx, transform_id, e.kd, k, &e.scale)
		         || !spr_near(e.kd)) why = SPR_KIND;   // too far for hqs_affine to take the frame off
		else
		{
			if ((g_spr.stage[0] != g_spr.size[0] || g_spr.stage[1] != g_spr.size[1]) && ctx->offscreen_depth == 0 && g_spr.file != 2)
			{
				const int f[2] = { hqs_frame[0], hqs_frame[1] }, p[2] = { hqs_phase[0], hqs_phase[1] };
				spr_sync(ctx);
				spr_ahead(ctx);
				memcpy(hqs_frame, f, sizeof(f));
				memcpy(hqs_phase, p, sizeof(p));
			}
			e.offset = offset; e.n = num_verts;
			e.transform_id = transform_id; e.cxform_id = cxform_id;
			e.times = cx[15];
			memcpy(e.frame, hqs_frame, sizeof(e.frame));
			memcpy(e.phase, hqs_phase, sizeof(e.phase));
			// The cop of the police card changed (bbr_cop_seam): not the painting of it that is in the file.
			const int cop = offset >= 6478005 && offset < 6478005 + 7539;
			e.sh = bbr_bar_up ? NULL : spr_shape(offset, (uint64_t) num_verts | (cop ? 1ull << 41 : 0));
			if (e.sh == NULL) why = SPR_FULL;
			else if (g_spr.log && e.sh->bad) { static int q; if (q++ < 30) fprintf(stderr, "[kind] bad: at %zu, %zu corners\n", offset, num_verts); why = SPR_KIND; }
			else if (e.sh->bad || !spr_box(ctx, &e)) why = SPR_KIND;
		}
	}
	if (why >= 0) { spr_sync(ctx); return spr_old(why); }
	if (g_spr.wait_n == SPR_WAIT) spr_sync(ctx);
	g_spr.wait[g_spr.wait_n++] = e;
	return 1;
}

// --- Text and the drawing API: a picture of its own for each content and place, whole pixels apart (h: hqs_kept's).
static int spr_kept(WebGPURenderContext* ctx, const uint64_t h[2], const double kd[7], u32 transform_id, u32 cxform_id, int text)
{
	const u32 m = g_hqs.m;
	if (g_spr.busy || !spr_begin(ctx) || bbr_bar_up) return 0;
	const int why = spr_state(ctx);
	if (why >= 0) return spr_old(why);
	int masked = 0;   // then the frame is still in kd, as in h, and the item's place is that on the stage
#if HQM
	masked = hqm_now != NULL;
#endif
	const float *cx = spr_cxform(ctx, cxform_id), *t = &hairline_xform[(size_t) transform_id * 16];
	if (cx == NULL || cx[19] != 0.0f || cx[15] != 1.0f) return spr_old(SPR_COLOUR);
	if (t[15] != 1.0f || t[11] == 1.0f || (!masked && !spr_near(kd))) return spr_old(SPR_KIND);
	SprShape* sh = spr_shape(h[0], h[1] | 1ull << 63);
	if (sh == NULL) return spr_old(SPR_FULL);
	if (sh->bad) return spr_old(SPR_KIND);
	if (sh->seen_at != hqs_clock) { sh->seen_at = hqs_clock; sh->seen++; }
	SprEl e;
	memset(&e, 0, sizeof(e));
	e.sh = sh;
	memcpy(e.kd, kd, sizeof(e.kd));
	memcpy(e.phase, hqs_phase, sizeof(e.phase));
	int at = sh->first - 1;
	if (at < 0 && spr_pending(sh, -1)) return spr_old(SPR_NEW);
	if (at < 0 && hqs_clock >= sh->wait)
	{
		// Its place is in h, so any that is saved is the right one.
		SprRec key = {0};
		key.a = sh->a; key.b = sh->b;
		int s = -1;
		if (g_spr.file == 1)
		{
			SDL_LockMutex(g_spr.lock);
			for (int i = g_spr.heads[spr_head_of(&key)]; i != 0 && s < 0; i = g_spr.saved[i - 1].next)
				if (g_spr.saved[i - 1].at > 0 && g_spr.saved[i - 1].r.a == key.a && g_spr.saved[i - 1].r.b == key.b) s = i - 1;
			SDL_UnlockMutex(g_spr.lock);
		}
		if (s >= 0 && g_spr.saved[s].r.w * g_spr.saved[s].r.h < SPR_SMALL && g_spr.ns < SPR_TIME) at = spr_load(ctx, sh, s);
		if (s >= 0 && at < 0 && g_spr.saved[s].at > 0) { spr_read_later(sh, -1, s); return spr_old(SPR_NEW); }
	}
	if (at < 0)
	{
		if (sh->seen < 3 || (g_spr.orders != 0 && g_spr.ns >= SPR_TIME) || !spr_may(0.0)) return spr_old(SPR_NEW);
		if (hqs_clock < sh->wait) return spr_old(SPR_FAST);
		const Uint64 t0 = SDL_GetTicksNS();
		u32 items = 0;
		int ok = 1;
		g_spr.orders++;
		if (!text)
		{
			ok = spr_items(m);
			for (u32 i = 0; ok && i < m; i++) ok = hqs_paths[i].done || hqs_scan_path(ctx, i);
			items = m;
		}
		else
		{
			const size_t runs = g_hqt.runs;
			hqs_vn = hqs_rn = 0;
			hqs_sub_n = hqs_row_n = hqt_part_n = 0;
			lqs_span_n = 0;
			lqs_curves_none();
			hqs_set_inverse(hqt_runs[0].kd);
			ok = spr_items(runs);
			for (size_t r = 0; ok && r < runs; r++)
			{
				HqsTextRun run = hqt_runs[r];
				run.kd[2] += run.frame[0] - hqs_frame[0];
				run.kd[5] += run.frame[1] - hqs_frame[1];
				lqa_light = run.light;
				ok = hqs_glyph_run(ctx, (const float (*)[3]) hqt_points + run.at, run.n, run.kd, run.sx, run.sy, 0);
				if (!ok || (r + 1 < runs && hqt_runs[r + 1].sx == run.sx && hqt_runs[r + 1].sy == run.sy)) continue;
				ok = hqt_join();
				if (!ok) break;
				hqs_items[items] = hqs_item(ctx, run.sx, run.sy, cxform_id, 0);
				hqs_items[items].breaks = items != 0 && (hqs_items[items].A < 0.999f || hqs_items[items - 1].A < 0.999f);
				items++;
				hqt_part_n = 0;
			}
			ok = ok && hqs_vn == 0;   // letters with a softness of their own are not made of these spans
			hqt_part_n = 0;
			hqs_vn = 0;
			lqs_span_n = 0;
		}
		for (u32 i = 0; ok && i < items; i++)
		{
			const HqsItem* q = &hqs_items[i];
			const u32 type = q->sx & 0xFFu;
			ok = q->solid || ((type == 0x10u || type == 0x12u || type == 0x13u) && (q->sy & 0xFFFFu) < ctx->static_gradient_count
			                  && ctx->gradient_data != NULL && ctx->uninv_mat_data != NULL);
			spr_of[i][0] = spr_of[i][1] = 0;
		}
		if (!ok || items == 0 || (items == 1 && spr_is_plain(&hqs_items[0])))
		{
			sh->bad = 1;
			if (!text) for (u32 i = 0; i < m; i++) hqs_paths[i].done = 0;
			if (!text) hqs_sub_n = hqs_row_n = 0;
			return spr_old(SPR_KIND);
		}
		SprRec rec;
		memset(&rec, 0, sizeof(rec));
		memcpy(rec.k, kd, 7 * sizeof(double));
		memcpy(rec.phase, hqs_phase, sizeof(rec.phase));
		rec.part = -1;
		sh->known = 1; sh->parts = 1;
		SprWork* w = spr_work_new(sh, 1, 1);
		if (w != NULL)
		{
			memcpy(w->k[0], kd, sizeof(w->k[0]));
			w->piece[0].rec = rec;
			if (!spr_work_add(ctx, w, items, 0, -1)) spr_work_free(w);
			else
			{
				const double px = 0.0625 * ((double) w->box[2] - w->box[0]) * ((double) w->box[3] - w->box[1]);
				at = spr_work_go(ctx, sh, w, g_spr.ns + px * SPR_PX_NS < SPR_TIME);
			}
		}
		g_spr.ns += SDL_GetTicksNS() - t0;
		// hqs_visible has cut the spans: whoever paints them now scans again.
		if (!text) for (u32 i = 0; i < m; i++) hqs_paths[i].done = 0;
		if (!text) hqs_sub_n = hqs_row_n = 0;
		if (at < 0 && spr_pending(sh, -1)) return spr_old(SPR_NEW);
		if (at < 0) { sh->wait = hqs_clock + 60; return spr_old(SPR_FULL); }
	}
	if (!dyn_vtx_room(ctx, 6)) return spr_old(SPR_FULL);
	g_spr.shelf[g_spr.item[at].page][g_spr.item[at].y / 16].used = hqs_clock;
	spr_put(ctx, &g_spr.item[at], kd, transform_id, cxform_id);
	return 1;
}
#endif

'''

STEPS = [
    ("\t\tlqs_x0 = lqs_y0 = -16384; lqs_x1 = lqs_y1 = 16384;\n\t}\n",
     "\t\tlqs_x0 = lqs_y0 = -16384; lqs_x1 = lqs_y1 = 16384;\n\t}\n"
     "\tif (spr_only_on) { lqs_x0 = spr_only[0]; lqs_y0 = spr_only[1]; lqs_x1 = spr_only[2]; lqs_y1 = spr_only[3]; }\n"),
    # the names that are needed before the code
    ("static WGPURenderPipeline draw_pipeline(const WebGPURenderContext* ctx, int stencil)\n",
     DECL + "static WGPURenderPipeline draw_pipeline(const WebGPURenderContext* ctx, int stencil)\n"),
    ("#if SCN\n\tif (scn_on()) scn_create_pipeline(ctx, rp_desc, &ds_normal);\n#endif\n",
     "#if MSAA_SAMPLES != 1 && HIGH_SCAN\n\tspr_create(ctx, rp_desc, &ds_test);\n#endif\n"
     "#if SCN\n\tif (scn_on()) scn_create_pipeline(ctx, rp_desc, &ds_normal);\n#endif\n"),
    ("\tp[slot] = cx[15] + cx[19];\n}\n\nstatic float hqs_cxform_alpha(",
     "\tp[slot] = cx[15] + cx[19];\n#if HIGH_SCAN\n\tspr_note_cxform(slot, cx);\n#endif\n}\n\nstatic float hqs_cxform_alpha("),
    # drawings and text that wait: what waits in g_spr came before them
    ("\tif (g_hqt.runs != 0) hqs_text_flush(ctx);\n#endif\n\tif (g_hqs.m == 0) return;\n",
     "\tif (g_hqt.runs != 0) hqs_text_flush(ctx);\n#endif\n\tif (g_hqs.m == 0) return;\n"
     "#if HIGH_SCAN\n\tspr_sync(ctx);\n\t{\n\t\tconst int was[2] = { hqs_frame[0], hqs_frame[1] };\n"
     "\t\tmemcpy(hqs_frame, g_hqs.frame, sizeof(hqs_frame));\n"
     "\t\tconst int done = spr_kept(ctx, g_hqs.h, g_hqs.kd, g_hqs.transform_id, g_hqs.cxform_id, 0);\n"
     "\t\tmemcpy(hqs_frame, was, sizeof(hqs_frame));\n"
     "\t\tif (done) { g_hqs.m = 0; return; }\n\t}\n#endif\n"),
    ("\tif (g_hqt.runs == 0) return 1;\n\tconst size_t runs = g_hqt.runs;\n",
     "\tif (g_hqt.runs == 0) return 1;\n\tspr_sync(ctx);\n\t{\n\t\tconst int was[2] = { hqs_frame[0], hqs_frame[1] };\n"
     "\t\tmemcpy(hqs_frame, hqt_runs[0].frame, sizeof(hqs_frame));\n"
     "\t\tconst int done = spr_kept(ctx, g_hqt.h, hqt_runs[0].kd, g_hqt.transform_id, g_hqt.cxform_id, 1);\n"
     "\t\tmemcpy(hqs_frame, was, sizeof(hqs_frame));\n"
     "\t\tif (done) { g_hqt.runs = g_hqt.points = 0; return 1; }\n\t}\n"
     "\tconst size_t runs = g_hqt.runs;\n"),
    ("void render_webgpu_draw_shape(WebGPURenderContext* ctx, size_t offset,\n",
     CODE + "void render_webgpu_draw_shape(WebGPURenderContext* ctx, size_t offset,\n"),
    ("\t\t\thqs_restage(ctx, range, &num_verts, &offset, transform_id, cxform_id);\n",
     "#if HIGH_SCAN\n\t\t\tif (spr_draw(ctx, range, num_verts, transform_id, cxform_id)) return;\n#endif\n"
     "\t\t\thqs_restage(ctx, range, &num_verts, &offset, transform_id, cxform_id);\n"),
    ("void render_webgpu_free(SWFAppContext* app_context, WebGPURenderContext* ctx)\n{\n",
     "void render_webgpu_free(SWFAppContext* app_context, WebGPURenderContext* ctx)\n{\n"
     "#if MSAA_SAMPLES != 1 && HIGH_SCAN\n\tspr_close();\n#endif\n"),
]

# Neither draw nor change what the open pass draws with, or see to it themselves. Written transforms and colours go to
# slots of their own.
NO_SYNC = {"draw_shape", "fit_dynamic_bitmap", "set_background", "hq_group", "lowq_fill_path", "lowq_stroke_path", "stroke_snap",
           "dyn_room", "clip_ref", "write_transform", "write_cxform", "update_vertices", "update_colors",
           "compose_sprite_transform", "upload_extra_transform_id", "upload_extra_transform", "upload_cxform_id",
           "upload_cxform", "blend_mode_is_layered", "set_filter_pad", "ensure_filter_resources", "text_clip", "text_paint", "free",
           "set_blend_mode", "request_capture", "request_browser_capture", "browser_capture_ready", "browser_capture_data"}
# Every other function of the renderer begins with SPR_SYNC.
PUBLIC = re.compile(r"^(?:void|int|u32) render_webgpu_(\w+)\(WebGPURenderContext\* ctx\b[^;{}]*\)\s*\{\n", re.M)


def art_sum():
    """Another one whenever a script that changes how the art looks does: older painted pictures are then left alone."""
    top, sums = pathlib.Path(__file__).resolve().parent, hashlib.sha256()
    for f in ("patch_bake.py", "patch_draw.py", "patch_paper.py", "patch_sprites.py", "../winport/win_art.c"):
        sums.update((top / f).read_bytes().replace(b"\r\n", b"\n"))
    return sums.hexdigest()[:16]


def apply(t):
    for old, new in STEPS:
        n = t.count(old)
        assert n == 1, f"patch_sprites: {n} of {old[:60]!r}"
        t = t.replace(old, new)
    t = t.replace("@ART@", art_sum())
    old = "void render_webgpu_set_blend_mode(WebGPURenderContext* ctx, u8 blend_mode)\n{\n"
    assert t.count(old) == 1, "patch_sprites: set_blend_mode"
    t = t.replace(old, old + "\tif (blend_mode > 1) SPR_SYNC(ctx);   // back to normal: what waits is normal\n")
    at = t.index(DECL)
    seen = set()

    def sync(m):
        if m.group(1) in NO_SYNC:
            return m.group(0)
        assert m.start() > at, f"patch_sprites: {m.group(1)} comes too early"
        seen.add(m.group(1))
        return m.group(0) + "\tSPR_SYNC(ctx);\n"

    t = PUBLIC.sub(sync, t)
    need = {"open_pass", "close_pass", "begin_clip_mask", "end_clip_mask", "end_clip", "restore_clip", "draw_morph",
            "draw_rect_ex", "draw_bitmap_tris", "draw_cov_runs", "suspend_pass", "resume_pass", "begin_offscreen_pass",
            "end_offscreen_pass", "composite_blend", "begin_child_layer", "end_child_layer", "begin_nested_filter",
            "capture_backdrop", "begin_turned_layer", "end_turned_layer", "upload_stage_transform", "compose_filter"}
    assert need <= seen, f"patch_sprites: no sync in {sorted(need - seen)}"
    return t
