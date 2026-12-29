// The renderer of BurritoBisonRevenge-soft.exe: render_webgpu.h's functions drawn by the
// processor. No GPU device, surface or texture is ever made; the frame goes to the window
// through SDL's window surface.
//
// Geometry: the sub-pixel span code of the normal renderer (4 x 4 samples a pixel), cut out
// of the generated render_webgpu.c by tools/build_soft.py. Pixels: soft_px.
#include <SDL3/SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <math.h>
#include <common.h>
#include <render_webgpu.h>
#include <rendering/root_version.h>
#include <swf.h>
#include <heap.h>
#include <libswf/generated_data.h>
#include <gradient_ramp.h>
#include <morph_paths.h>
#include <stroke_snap.h>
#include "soft_px.h"

#define MSAA_SAMPLES 4
#define HIGH_SCAN 2
#define edge_scan_on() 1

static float* hairline_xform = NULL;
static u32 hairline_xform_slots = 0;
static float hairline_stage[16];
extern int ng_movieRenderTablesActive(void);

#include "soft_scan_gen.h"

#define MISSING(name) do { static int said; if (!said) { said = 1; \
	fprintf(stderr, "soft renderer: not implemented: %s\n", name); } } while (0)

#define PAD_MAX 256
#define DEPTH_MAX 24
#define MASK_MAX 64
#define CHUNK 512
#define CLIP_EXTRA 256          // px scanned beyond the stage, so a cached shape may move
#define CACHE_SLOTS 8192
#define CACHE_BYTES (48u << 20)

static inline int imin(int a, int b) { return a < b ? a : b; }
static inline int imax(int a, int b) { return a > b ? a : b; }
static inline u32 div255(u32 v) { v += 128; return (v + (v >> 8)) >> 8; }
static inline float clamp01(float v) { return v < 0.0f ? 0.0f : v > 1.0f ? 1.0f : v; }
static inline int rect_empty(SoftRect r) { return r.x1 <= r.x0 || r.y1 <= r.y0; }
static inline SoftRect rect_cut(SoftRect a, SoftRect b)
{
	SoftRect r = { imax(a.x0, b.x0), imax(a.y0, b.y0), imin(a.x1, b.x1), imin(a.y1, b.y1) };
	if (rect_empty(r)) r.x0 = r.y0 = r.x1 = r.y1 = 0;
	return r;
}
static inline void rect_join(SoftRect* a, SoftRect b)
{
	if (rect_empty(b)) return;
	if (rect_empty(*a)) { *a = b; return; }
	a->x0 = imin(a->x0, b.x0); a->y0 = imin(a->y0, b.y0);
	a->x1 = imax(a->x1, b.x1); a->y1 = imax(a->y1, b.y1);
}

static void* grow(void* p, size_t* cap, size_t need, size_t size)
{
	if (p != NULL && need <= *cap) return p;
	size_t c = *cap ? *cap : 256;
	while (c < need) c *= 2;
	void* q = realloc(p, c * size);
	if (q == NULL) { fprintf(stderr, "soft renderer: out of memory\n"); exit(EXIT_FAILURE); }
	*cap = c;
	return q;
}

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
// px = stage px + (ox, oy). All pixels outside `dirty` are zero (not the stage itself).
typedef struct { uint32_t* px; int w, h, ox, oy, mask_base; SoftRect dirty; size_t cap; u32 ref, cap_depth; } Target;
typedef struct { uint8_t* m; SoftRect box; } Mask;   // stage px, W x H

static int W, H;                    // stage
static Target tg[DEPTH_MAX];        // 0 = the frame
static int depth;
static int lost_depth;              // offscreen passes beyond DEPTH_MAX
static Target snap[DEPTH_MAX];
static Target scratch;              // filter results
static Target seam;                 // partial pixels of fills lying beside each other
static int* seam_lo = NULL;
static int* seam_hi = NULL;
static int seam_open, seam_group;
static SoftRect seam_box;
static Mask mask[MASK_MAX];
static int mask_top;                // active levels
static int blend_now;               // set_blend_mode
static int filter_pad;
static float group_m = 1.0f, group_o = 0.0f;
static struct { int on; float bx, by; int quality; } blur;
static int shift_x, shift_y;   // set_blur_shift, for the next composed filter
static int cm_keep_empty;
static SoftRect cm_bias;

static u32 static_verts;
static u32 static_gradients;
static float* uninv_inv = NULL;     // 6 floats per static matrix: local twips -> gradient / texel
static u32 n_mats;
static float* cxf = NULL;           // 20 per slot
static u32 cxf_slots;
static uint8_t* cxf_identity = NULL;

typedef struct { const uint8_t* px; int w, h; int levels; uint32_t** mip; } Mips;
static Mips* mips = NULL;
static size_t mips_n = 0;

// The path the next draw paints (render_webgpu_lowq_fill_path / _stroke_path).
static struct { const float (*path)[3]; u32 n, verts, flags, style; int stroke, nonzero; double decl; } next;

// ---------------------------------------------------------------------------
// Geometry: spans of coverage, relative to a whole-pixel frame
// ---------------------------------------------------------------------------
typedef struct { int16_t x, y; int16_t len; int16_t pad; int32_t cov; } Span;   // cov -1 = full
typedef struct { Span* s; size_t n, cap; uint8_t* cov; size_t ncov, capcov; } Geo;

static inline void geo_reset(Geo* g) { g->n = 0; g->ncov = 0; }

static inline void geo_span(Geo* g, int x, int y, int len, int32_t cov)
{
	if (g->n >= g->cap) g->s = grow(g->s, &g->cap, g->n + 1, sizeof(Span));
	Span* s = &g->s[g->n++];
	s->x = (int16_t) x; s->y = (int16_t) y; s->len = (int16_t) len; s->pad = 0; s->cov = cov;
}

static inline uint8_t* geo_cov(Geo* g, int len)
{
	if (g->ncov + len > g->capcov) g->cov = grow(g->cov, &g->capcov, g->ncov + len, 1);
	uint8_t* p = g->cov + g->ncov;
	g->ncov += len;
	return p;
}

// Window of the scan, sub-pixels, relative to frame (fx, fy).
static void scan_begin(int fx, int fy)
{
	lqs_cross_n = 0;
	lqs_fail = 0;
	lqs_x0 = 4 * (-CLIP_EXTRA - fx); lqs_x1 = 4 * (W + CLIP_EXTRA - fx);
	lqs_y0 = 4 * (-CLIP_EXTRA - fy); lqs_y1 = 4 * (H + CLIP_EXTRA - fy);
	lqs_high = 1;
	lqs_strip = 0;
	lqs_at[0] = 4 * fx; lqs_at[1] = 4 * fy;
}

static SoftRect geo_box(const Geo* g, size_t a, size_t b)
{
	SoftRect r = { INT_MAX, INT_MAX, INT_MIN, INT_MIN };
	for (size_t i = a; i < b; i++)
	{
		const Span* s = &g->s[i];
		if (s->x < r.x0) r.x0 = s->x;
		if (s->y < r.y0) r.y0 = s->y;
		if (s->x + s->len > r.x1) r.x1 = s->x + s->len;
		if (s->y + 1 > r.y1) r.y1 = s->y + 1;
	}
	if (b <= a) r.x0 = r.y0 = r.x1 = r.y1 = 0;
	return r;
}

// Turns the crossings in lqs_cross into spans (4 sub-rows x 4 sub-columns a pixel).
// 0 = a row does not close (the caller then fills the triangles).
static int scan_spans(Geo* g, int nonzero)
{
	typedef struct { int x, w; } Cut;
	static Cut* cut = NULL; static size_t cut_cap = 0;
	static u32* at = NULL; static size_t at_cap = 0;
	static int16_t* delta = NULL; static size_t delta_cap = 0;
	const size_t n = lqs_cross_n;
	const LowqCross* c = lqs_cross;
	if (lqs_fail) return 0;
	if (n == 0) return 1;
	int lo = c[0].r, hi = c[0].r, xlo = c[0].x, xhi = c[0].x;
	for (size_t i = 1; i < n; i++)
	{
		if (c[i].r < lo) lo = c[i].r;
		if (c[i].r > hi) hi = c[i].r;
		if (c[i].x < xlo) xlo = c[i].x;
		if (c[i].x > xhi) xhi = c[i].x;
	}
	const int open_x = lqs_open_x == INT_MIN ? INT_MIN : imin(lqs_open_x, lqs_x1);
	if (!nonzero && open_x != INT_MIN && open_x > xhi) xhi = open_x;
	const size_t rows = (size_t) (hi - lo) + 1;
	const int px0 = xlo >> 2, pw = (xhi >> 2) - px0 + 3;
	cut = grow(cut, &cut_cap, n, sizeof(Cut));
	at = grow(at, &at_cap, 2 * (rows + 1), sizeof(u32));
	delta = grow(delta, &delta_cap, (size_t) pw, sizeof(int16_t));
	u32* first = at;
	u32* end = at + rows + 1;
	memset(end, 0, (rows + 1) * sizeof(u32));
	for (size_t i = 0; i < n; i++) end[c[i].r - lo + 1]++;
	for (size_t r = 0; r < rows; r++) { end[r + 1] += end[r]; first[r] = end[r]; }
	for (size_t i = 0; i < n; i++)
	{
		const size_t r = (size_t) (c[i].r - lo);
		const u32 b = first[r];
		const int x = c[i].x;
		u32 j = end[r]++;
		for (; j > b && cut[j - 1].x > x; j--) cut[j] = cut[j - 1];
		cut[j].x = x; cut[j].w = c[i].w;
	}
	memset(delta, 0, (size_t) pw * sizeof(int16_t));
	const size_t had_n = g->n, had_cov = g->ncov;
	int bad = 0;
	int row = lo >> 2;
	int mn = INT_MAX, mx = INT_MIN;
	#define SUB(a_, b_) do { const int a = (a_) - 4 * px0, b = (b_) - 4 * px0; \
		delta[a >> 2] += (int16_t) (4 - (a & 3)); delta[(a >> 2) + 1] += (int16_t) (a & 3); \
		delta[b >> 2] -= (int16_t) (4 - (b & 3)); delta[(b >> 2) + 1] -= (int16_t) (b & 3); \
		if ((a >> 2) < mn) mn = a >> 2; if ((b >> 2) + 1 > mx) mx = (b >> 2) + 1; } while (0)
	for (size_t r = 0; r <= rows; r++)
	{
		const int y = r < rows ? (lo + (int) r) >> 2 : INT_MAX;
		if (y != row && mn <= mx)
		{
			// Flush the pixel row.
			int sum = 0, x = mn;
			while (x <= mx)
			{
				sum += delta[x]; delta[x] = 0;
				if (sum == 0) { x++; continue; }
				int e = x + 1;
				while (e <= mx && delta[e] == 0) e++;
				const int len = e - x;
				const uint8_t v = (uint8_t) ((imin(sum, 16) * 255 + 8) / 16);
				if (sum >= 16 && len >= 4) geo_span(g, px0 + x, row, len, -1);
				else
				{
					Span* last = g->n > had_n ? &g->s[g->n - 1] : NULL;
					if (last != NULL && last->cov >= 0 && last->y == row && last->x + last->len == px0 + x
					    && (size_t) last->cov + last->len == g->ncov)
					{
						memset(geo_cov(g, len), v, (size_t) len);
						last->len = (int16_t) (last->len + len);
					}
					else
					{
						const int32_t off = (int32_t) g->ncov;
						memset(geo_cov(g, len), v, (size_t) len);
						geo_span(g, px0 + x, row, len, off);
					}
				}
				x = e;
			}
			mn = INT_MAX; mx = INT_MIN;
		}
		if (r == rows) break;
		row = y;
		int wind = 0, sum = 0, in = 0, x0 = 0;
		for (u32 i = first[r]; i < end[r]; i++)
		{
			sum += cut[i].w;
			wind = nonzero ? sum : wind ^ 1;
			const int now = wind != 0, x = cut[i].x;
			if (now && !in) x0 = x;
			else if (!now && in && x > x0) SUB(x0, x);
			in = now;
		}
		if (!nonzero && open_x != INT_MIN)
		{
			if (in && open_x > x0) SUB(x0, open_x);
			in = sum = 0;
		}
		bad |= sum | in;
	}
	#undef SUB
	if (bad) { g->n = had_n; g->ncov = had_cov; return 0; }
	return 1;
}

// An axis-parallel rect in sub-pixels, without crossings.
static void rect_spans(Geo* g, int x0, int y0, int x1, int y1)
{
	if (x1 <= x0 || y1 <= y0) return;
	const int px0 = x0 >> 2, px1 = (x1 + 3) >> 2;
	for (int y = y0 >> 2; y < (y1 + 3) >> 2; y++)
	{
		const int rows = imin(y1, 4 * y + 4) - imax(y0, 4 * y);
		const int a = imin(4 - (x0 & 3), x1 - x0), b = x1 & 3;
		int left = px0, right = px1;
		if (rows == 4)
		{
			if (x0 & 3) left++;
			if (b) right--;
			if (left > px0) { const int32_t off = (int32_t) g->ncov; *geo_cov(g, 1) = (uint8_t) ((a * 4 * 255 + 8) / 16); geo_span(g, px0, y, 1, off); }
			if (right > left) geo_span(g, left, y, right - left, -1);
			if (right < px1 && px1 - 1 >= left) { const int32_t off = (int32_t) g->ncov; *geo_cov(g, 1) = (uint8_t) ((b * 4 * 255 + 8) / 16); geo_span(g, px1 - 1, y, 1, off); }
		}
		else
		{
			const int32_t off = (int32_t) g->ncov;
			uint8_t* cov = geo_cov(g, px1 - px0);
			for (int x = px0; x < px1; x++)
				cov[x - px0] = (uint8_t) (((imin(x1, 4 * x + 4) - imax(x0, 4 * x)) * rows * 255 + 8) / 16);
			geo_span(g, px0, y, px1 - px0, off);
		}
	}
}

static void tri_edges(double ax, double ay, double bx, double by, double cx, double cy)
{
	const double area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
	if (!(area != 0.0) || !isfinite(area)) return;
	if (area < 0) { double t = bx; bx = cx; cx = t; t = by; by = cy; cy = t; }
	// lqs_line samples whole sub-rows; a sample stands for the middle of its sub-row.
	lqs_line(ax, ay - 0.5, bx, by - 0.5, 1);
	lqs_line(bx, by - 0.5, cx, cy - 0.5, 1);
	lqs_line(cx, cy - 0.5, ax, ay - 0.5, 1);
}

// ---------------------------------------------------------------------------
// Paint
// ---------------------------------------------------------------------------
enum { P_SOLID, P_LINEAR, P_RADIAL, P_FOCAL, P_BITMAP };
typedef struct {
	int type;
	uint32_t solid;
	double ux, uy, u0, vx, vy, v0;    // stage px (at pixel centres) -> gradient 0..1 / texels
	int spread;
	float focal;
	const uint32_t* tex;
	int tw, th, repeat, smooth, swap, copy, cx_on;
	SoftCx cx;
	uint32_t lut[256];
} Paint;

static inline uint32_t premul_rgba(float r, float g, float b, float a)
{
	a = clamp01(a);
	return (uint32_t) (clamp01(r) * a * 255.0f + 0.5f) | (uint32_t) (clamp01(g) * a * 255.0f + 0.5f) << 8
	     | (uint32_t) (clamp01(b) * a * 255.0f + 0.5f) << 16 | (uint32_t) (a * 255.0f + 0.5f) << 24;
}

static inline const float* cx_of(u32 slot) { return cxf != NULL && slot < cxf_slots ? cxf + (size_t) slot * 20 : NULL; }

static void paint_solid(Paint* p, const float c[4], u32 cxid)
{
	const float* m = cx_of(cxid);
	p->type = P_SOLID;
	if (m == NULL || cxf_identity[cxid]) p->solid = premul_rgba(c[0], c[1], c[2], c[3]);
	else p->solid = premul_rgba(c[0] * m[0] + m[16], c[1] * m[5] + m[17], c[2] * m[10] + m[18], c[3] * m[15] + m[19]);
}

static void paint_ramp(Paint* p, const uint8_t* ramp, u32 cxid)
{
	const float* m = cx_of(cxid);
	const int plain = m == NULL || cxf_identity[cxid];
	for (int i = 0; i < 256; i++)
	{
		const uint8_t* s = ramp + 4 * i;
		if (plain)
		{
			const u32 a = s[3];
			p->lut[i] = div255(s[0] * a) | div255(s[1] * a) << 8 | div255(s[2] * a) << 16 | a << 24;
		}
		else
			p->lut[i] = premul_rgba(s[0] / 255.0f * m[0] + m[16], s[1] / 255.0f * m[5] + m[17],
			                        s[2] / 255.0f * m[10] + m[18], s[3] / 255.0f * m[15] + m[19]);
	}
}

// inv = local twips -> paint space (u = i0 x + i2 y + i4, v = i1 x + i3 y + i5);
// dev = local twips -> stage px (x = d0 x + d1 y + d2, y = d3 x + d4 y + d5). 0 = flat.
static int paint_map(Paint* p, const double dev[6], const float inv[6], double scale, double shift)
{
	const double det = dev[0] * dev[4] - dev[1] * dev[3];
	if (!(fabs(det) > 1e-14)) return 0;
	const double a = dev[4] / det, b = -dev[1] / det, c = -dev[3] / det, d = dev[0] / det;
	const double e = -(a * dev[2] + b * dev[5]), f = -(c * dev[2] + d * dev[5]);
	p->ux = scale * (inv[0] * a + inv[2] * c); p->uy = scale * (inv[0] * b + inv[2] * d);
	p->u0 = scale * (inv[0] * e + inv[2] * f + inv[4]) + shift;
	p->vx = scale * (inv[1] * a + inv[3] * c); p->vy = scale * (inv[1] * b + inv[3] * d);
	p->v0 = scale * (inv[1] * e + inv[3] * f + inv[5]) + shift;
	return 1;
}

static int invert_affine(const float* m16, float out[6])
{
	const double a = m16[0], b = m16[1], c = m16[4], d = m16[5], tx = m16[12], ty = m16[13];
	const double det = a * d - b * c;
	if (!(fabs(det) > 1e-20))
	{
		out[0] = out[3] = 1.0f; out[1] = out[2] = out[4] = out[5] = 0.0f;
		return 0;
	}
	out[0] = (float) (d / det); out[1] = (float) (-b / det);
	out[2] = (float) (-c / det); out[3] = (float) (a / det);
	out[4] = (float) ((c * ty - d * tx) / det); out[5] = (float) ((b * tx - a * ty) / det);
	return 1;
}

static void paint_finish_bitmap(Paint* p)
{
	p->copy = fabs(p->ux - 1.0) < 1e-5 && fabs(p->vy - 1.0) < 1e-5 && fabs(p->uy) < 1e-6 && fabs(p->vx) < 1e-6;
	if (p->copy)
	{
		const double fx = p->u0 - floor(p->u0), fy = p->v0 - floor(p->v0);
		if (p->smooth && (fabs(fx) > 2e-3 && fabs(fx - 1) > 2e-3)) p->copy = 0;
		if (p->smooth && (fabs(fy) > 2e-3 && fabs(fy - 1) > 2e-3)) p->copy = 0;
	}
}

static void paint_bitmap(Paint* p, const uint32_t* tex, int w, int h, int repeat, int smooth, int swap, u32 cxid)
{
	const float* m = cx_of(cxid);
	p->type = P_BITMAP;
	p->tex = tex; p->tw = w; p->th = h;
	p->repeat = repeat; p->smooth = smooth; p->swap = swap; p->copy = 0;
	p->cx_on = m != NULL && !cxf_identity[cxid];
	if (p->cx_on)
	{
		p->cx.mul[0] = m[0]; p->cx.mul[1] = m[5]; p->cx.mul[2] = m[10]; p->cx.mul[3] = m[15];
		for (int i = 0; i < 4; i++) p->cx.add[i] = m[16 + i];
	}
}

// Box-filtered smaller copy of a static bitmap, made when first asked for.
static const uint32_t* mip_level(u32 id, int level, int* w, int* h)
{
	Mips* m = &mips[id];
	if (m->mip == NULL) m->mip = calloc(16, sizeof(uint32_t*));
	const uint32_t* src = (const uint32_t*) m->px;
	int cw = m->w, ch = m->h;
	for (int l = 1; l <= level && l < 16 && (cw > 1 || ch > 1); l++)
	{
		const int nw = imax(cw >> 1, 1), nh = imax(ch >> 1, 1);
		if (m->mip[l] == NULL)
		{
			uint32_t* d = malloc((size_t) nw * nh * 4);
			if (d == NULL) break;
			for (int y = 0; y < nh; y++)
				for (int x = 0; x < nw; x++)
				{
					const int x1 = imin(2 * x + 1, cw - 1), y1 = imin(2 * y + 1, ch - 1);
					const uint32_t a = src[(size_t) (2 * y) * cw + 2 * x], b = src[(size_t) (2 * y) * cw + x1];
					const uint32_t c = src[(size_t) y1 * cw + 2 * x], e = src[(size_t) y1 * cw + x1];
					const uint32_t lo = ((a & 0xFF00FF) + (b & 0xFF00FF) + (c & 0xFF00FF) + (e & 0xFF00FF)) >> 2;
					const uint32_t hi = (((a >> 8) & 0xFF00FF) + ((b >> 8) & 0xFF00FF) + ((c >> 8) & 0xFF00FF) + ((e >> 8) & 0xFF00FF)) >> 2;
					d[(size_t) y * nw + x] = (lo & 0xFF00FF) | (hi & 0xFF00FF) << 8;
				}
			m->mip[l] = d;
		}
		src = m->mip[l]; cw = nw; ch = nh;
	}
	*w = cw; *h = ch;
	return src;
}

// A static bitmap by id, on its mip level when the drawing shrinks it.
static int paint_static_bitmap(Paint* p, const WebGPURenderContext* ctx, u32 id, const double dev[6], const float inv[6],
                               int repeat, int smooth, u32 cxid)
{
	if (id >= mips_n || mips[id].px == NULL || mips[id].w <= 0 || mips[id].h <= 0) return 0;
	paint_bitmap(p, (const uint32_t*) mips[id].px, mips[id].w, mips[id].h, repeat, smooth, 0, cxid);
	if (!paint_map(p, dev, inv, 1.0, 0.0)) return 0;
	const double wu = hypot(p->ux, p->uy), wv = hypot(p->vx, p->vy), least = wu < wv ? wu : wv;
	if (smooth && least >= 2.0)
	{
		const int level = imin((int) floor(log2(least)), 15);
		int w, h;
		p->tex = mip_level(id, level, &w, &h);
		const double kx = (double) w / p->tw, ky = (double) h / p->th;
		p->ux *= kx; p->uy *= kx; p->u0 *= kx;
		p->vx *= ky; p->vy *= ky; p->v0 *= ky;
		p->tw = w; p->th = h;
	}
	paint_finish_bitmap(p);
	return 1;
}

static inline int wrap_i(int v, int n, int repeat)
{
	if ((unsigned) v < (unsigned) n) return v;
	if (!repeat) return v < 0 ? 0 : n - 1;
	v %= n;
	return v < 0 ? v + n : v;
}

static inline int spread_i(int i, int spread)
{
	if (spread == 2) return i & 255;          // repeat
	if (spread == 1) { i &= 511; return i > 255 ? 511 - i : i; }   // reflect
	return i < 0 ? 0 : i > 255 ? 255 : i;
}

// n source pixels (premultiplied, not yet covered) for stage pixels x.. of row y.
static void paint_row(const Paint* p, uint32_t* out, int x, int y, int n)
{
	const double X = x + 0.5, Y = y + 0.5;
	double u = p->u0 + p->ux * X + p->uy * Y;
	double v = p->v0 + p->vx * X + p->vy * Y;
	if (p->type == P_LINEAR)
	{
		if (fabs(u) > 1e6) u = u > 0 ? 1e6 : -1e6;
		int64_t U = (int64_t) ((u * 256.0 + 0.0005) * 65536.0);
		const int64_t dU = (int64_t) (p->ux * 256.0 * 65536.0);
		for (int i = 0; i < n; i++, U += dU) out[i] = p->lut[spread_i((int) (U >> 16), p->spread)];
		return;
	}
	if (p->type == P_RADIAL || p->type == P_FOCAL)
	{
		float a = (float) (u * 2.0 - 1.0), b = (float) (v * 2.0 - 1.0);
		const float da = (float) (p->ux * 2.0), db = (float) (p->vx * 2.0), f = p->focal;
		if (p->type == P_RADIAL)
			for (int i = 0; i < n; i++, a += da, b += db)
			{
				const float t = sqrtf(a * a + b * b) * 256.0f;
				out[i] = p->lut[spread_i((int) (t < 1e8f ? t : 1e8f), p->spread)];
			}
		else
			for (int i = 0; i < n; i++, a += da, b += db)
			{
				float dx = f - a, dy = -b;
				const float l = sqrtf(dx * dx + dy * dy);
				float t = 0.0f;
				if (l > 1e-6f)
				{
					dx /= l; dy /= l;
					const float root = 1.0f - f * f * dy * dy;
					const float den = sqrtf(root > 0 ? root : 0) + f * dx;
					t = fabsf(den) > 1e-6f ? l / den : 1e6f;
				}
				t = t * 256.0f + 0.5f;
				out[i] = p->lut[spread_i((int) (t < 1e8f && t > -1e8f ? t : 1e8f), p->spread)];
			}
		return;
	}
	const int tw = p->tw, th = p->th, rep = p->repeat;
	if (p->copy)
	{
		const int sx = (int) floor(u), sy = wrap_i((int) floor(v), th, rep);
		const uint32_t* row = p->tex + (size_t) sy * tw;
		int i = 0;
		while (i < n)
		{
			const int k = sx + i;
			if ((unsigned) k < (unsigned) tw || rep)
			{
				const int at = wrap_i(k, tw, rep), run = imin(n - i, tw - at);
				memcpy(out + i, row + at, (size_t) run * 4);
				i += run;
			}
			else out[i++] = row[k < 0 ? 0 : tw - 1];
		}
	}
	else
	{
		if (p->smooth) { u -= 0.5; v -= 0.5; }
		if (fabs(u) > 1e7) u = u > 0 ? 1e7 : -1e7;
		if (fabs(v) > 1e7) v = v > 0 ? 1e7 : -1e7;
		int64_t U = (int64_t) floor(u * 65536.0), V = (int64_t) floor(v * 65536.0);
		const int64_t dU = (int64_t) (p->ux * 65536.0), dV = (int64_t) (p->vx * 65536.0);
		if (!p->smooth)
		{
			for (int i = 0; i < n; i++, U += dU, V += dV)
				out[i] = p->tex[(size_t) wrap_i((int) (V >> 16), th, rep) * tw + wrap_i((int) (U >> 16), tw, rep)];
		}
		else
		{
			for (int i = 0; i < n; i++, U += dU, V += dV)
			{
				const int tx = (int) (U >> 16), ty = (int) (V >> 16);
				const u32 fx = (u32) (U >> 8) & 255, fy = (u32) (V >> 8) & 255;
				int x0, x1, y0, y1;
				if ((unsigned) tx < (unsigned) (tw - 1)) { x0 = tx; x1 = tx + 1; }
				else { x0 = wrap_i(tx, tw, rep); x1 = wrap_i(tx + 1, tw, rep); }
				if ((unsigned) ty < (unsigned) (th - 1)) { y0 = ty; y1 = ty + 1; }
				else { y0 = wrap_i(ty, th, rep); y1 = wrap_i(ty + 1, th, rep); }
				const uint32_t* r0 = p->tex + (size_t) y0 * tw;
				const uint32_t* r1 = p->tex + (size_t) y1 * tw;
				const uint32_t a = r0[x0], b = r0[x1], c = r1[x0], d = r1[x1];
				if (a == b && a == c && a == d) { out[i] = a; continue; }
				// two channels at a time, 8.8 weights
				const uint64_t M = 0x000000FF000000FFull;
				#define TWO(q) (((uint64_t) ((q) & 0xFF)) | ((uint64_t) (((q) >> 16) & 0xFF) << 32))
				#define TWOH(q) (((uint64_t) (((q) >> 8) & 0xFF)) | ((uint64_t) ((q) >> 24) << 32))
				const uint64_t top = TWO(a) * (256 - fx) + TWO(b) * fx, bot = TWO(c) * (256 - fx) + TWO(d) * fx;
				const uint64_t toph = TWOH(a) * (256 - fx) + TWOH(b) * fx, both = TWOH(c) * (256 - fx) + TWOH(d) * fx;
				const uint64_t lo = ((top * (256 - fy) + bot * fy) >> 16) & M;
				const uint64_t hi = ((toph * (256 - fy) + both * fy) >> 16) & M;
				#undef TWO
				#undef TWOH
				out[i] = (uint32_t) (lo & 0xFF) | (uint32_t) (hi & 0xFF) << 8
				       | (uint32_t) (lo >> 32) << 16 | (uint32_t) (hi >> 32) << 24;
			}
		}
	}
	if (p->swap)
		for (int i = 0; i < n; i++)
		{
			const uint32_t c = out[i];
			out[i] = (c & 0xFF00FF00u) | ((c >> 16) & 0xFF) | ((c & 0xFF) << 16);
		}
	if (p->cx_on) soft_cx_span(out, n, &p->cx);
}

// ---------------------------------------------------------------------------
// Painting spans
// ---------------------------------------------------------------------------
typedef struct {
	const Paint* p;
	const Span* s; size_t n;
	const uint8_t* cov;
	int fx, fy;              // frame: span + frame = stage px
	SoftRect clip;           // stage px
	const uint8_t* mask;     // stage, or NULL
	uint8_t* capture;        // write coverage here instead of painting
	int use_seam;
} Job;

static void job_rows(void* arg, int y0, int y1)
{
	const Job* j = arg;
	const Paint* p = j->p;
	Target* t = &tg[depth];
	uint32_t src[CHUNK], tmp[CHUNK];
	uint8_t covbuf[CHUNK];
	// first span of row y0 (spans are in row order)
	size_t lo = 0, hi = j->n;
	while (lo < hi)
	{
		const size_t mid = (lo + hi) / 2;
		if (j->s[mid].y + j->fy < y0) lo = mid + 1;
		else hi = mid;
	}
	for (size_t i = lo; i < j->n; i++)
	{
		const Span* s = &j->s[i];
		const int y = s->y + j->fy;
		if (y >= y1) break;
		int x = s->x + j->fx, len = s->len;
		const uint8_t* cov = s->cov >= 0 ? j->cov + s->cov : NULL;
		if (x < j->clip.x0) { const int d = j->clip.x0 - x; if (cov) cov += d; x += d; len -= d; }
		if (x + len > j->clip.x1) len = j->clip.x1 - x;
		while (len > 0)
		{
			const int n = imin(len, CHUNK);
			const uint8_t* c = cov;
			if (j->capture != NULL)
			{
				uint8_t* m = j->capture + (size_t) y * W + x;
				if (c == NULL) memset(m, 255, (size_t) n);
				else for (int k = 0; k < n; k++) m[k] = (uint8_t) (m[k] + c[k] - div255((u32) m[k] * c[k]));
				goto more;
			}
			if (j->mask != NULL)
			{
				const uint8_t* m = j->mask + (size_t) y * W + x;
				int any = 0, full = 1;
				for (int k = 0; k < n; k++) { any |= m[k]; full &= m[k] == 255; }
				if (!any) goto more;
				if (!full)
				{
					if (c == NULL) c = m;
					else { for (int k = 0; k < n; k++) covbuf[k] = (uint8_t) div255((u32) c[k] * m[k]); c = covbuf; }
				}
			}
			uint32_t* dst = t->px + (size_t) (y + t->oy) * t->w + x + t->ox;
			const int partial = j->use_seam && cov != NULL;
			if (blend_now == 0 && !partial)
			{
				if (p->type == P_SOLID) soft_span_solid(dst, c, n, p->solid);
				else
				{
					paint_row(p, src, x, y, n);
					soft_span_src(dst, src, c, n);
				}
			}
			else
			{
				memset(tmp, 0, (size_t) n * 4);
				if (p->type == P_SOLID) soft_span_solid(tmp, c, n, p->solid);
				else
				{
					paint_row(p, src, x, y, n);
					soft_span_src(tmp, src, c, n);
				}
				if (partial)
				{
					uint8_t* q = (uint8_t*) (seam.px + (size_t) (y + t->oy) * t->w + x + t->ox);
					const uint8_t* a = (const uint8_t*) tmp;
					for (int k = 0; k < 4 * n; k++) q[k] = (uint8_t) imin(q[k] + a[k], 255);
					const int row = y + t->oy;
					if (x + t->ox < seam_lo[row]) seam_lo[row] = x + t->ox;
					if (x + t->ox + n > seam_hi[row]) seam_hi[row] = x + t->ox + n;
				}
				else
				{
					SoftImg d = { dst, n, 1, n }, a = { tmp, n, 1, n };
					const SoftRect r = { 0, 0, n, 1 };
					soft_blend(&d, &a, 0, 0, r, blend_now, 1.0f, NULL, 0);
				}
			}
		more:
			x += n; len -= n;
			if (cov) cov += n;
		}
	}
}

// The stage rect a draw may touch, and the mask that applies. 0 = nothing.
static int draw_window(const WebGPURenderContext* ctx, SoftRect* clip, const uint8_t** m, uint8_t** capture)
{
	const Target* t = &tg[depth];
	SoftRect r = { -t->ox, -t->oy, t->w - t->ox, t->h - t->oy };
	const SoftRect stage = { 0, 0, W, H };
	*m = NULL;
	*capture = NULL;
	if (lost_depth > 0) return 0;
	if (ctx->mask_capture_depth > 0)
	{
		if (mask_top >= MASK_MAX || mask[mask_top].m == NULL) return 0;
		*capture = mask[mask_top].m;
		*clip = stage;
		return 1;
	}
	if (mask_top > t->mask_base)
	{
		const Mask* k = &mask[mask_top - 1];
		r = rect_cut(rect_cut(r, stage), k->box);
		*m = k->m;
	}
	*clip = r;
	return !rect_empty(r);
}

static void paint_spans(const WebGPURenderContext* ctx, const Paint* p, const Geo* g, size_t a, size_t n,
                        SoftRect box, int fx, int fy, int use_seam)
{
	Job j;
	if (n == 0) return;
	j.p = p; j.s = g->s + a; j.n = n; j.cov = g->cov; j.fx = fx; j.fy = fy;
	if (!draw_window(ctx, &j.clip, &j.mask, &j.capture)) return;
	const SoftRect at = { box.x0 + fx, box.y0 + fy, box.x1 + fx, box.y1 + fy };
	const SoftRect r = rect_cut(j.clip, at);
	if (rect_empty(r)) return;
	j.clip = r;
	Target* t = &tg[depth];
	j.use_seam = use_seam && j.capture == NULL && blend_now == 0 && seam_open;
	const SoftRect in_target = { r.x0 + t->ox, r.y0 + t->oy, r.x1 + t->ox, r.y1 + t->oy };
	if (j.capture != NULL) rect_join(&mask[mask_top].box, r);
	else
	{
		rect_join(&t->dirty, in_target);
		if (j.use_seam) rect_join(&seam_box, in_target);
	}
	const int heavy = p->type != P_SOLID || j.mask != NULL;
	if ((r.y1 - r.y0) >= 16 && (long) (r.x1 - r.x0) * (r.y1 - r.y0) > (heavy ? 12000 : 60000))
		soft_parallel(job_rows, &j, r.y0, r.y1);
	else job_rows(&j, r.y0, r.y1);
}

static int target_size(Target* t, int w, int h)
{
	const size_t need = (size_t) w * h;
	if (need > t->cap)
	{
		uint32_t* px = calloc(need, 4);
		if (px == NULL) return 0;
		free(t->px);
		t->px = px; t->cap = need;
		t->dirty.x0 = t->dirty.y0 = t->dirty.x1 = t->dirty.y1 = 0;
		t->w = w; t->h = h;
		return 1;
	}
	if (t->w != w || t->h != h)
	{
		memset(t->px, 0, t->cap * 4);
		t->dirty.x0 = t->dirty.y0 = t->dirty.x1 = t->dirty.y1 = 0;
		t->w = w; t->h = h;
	}
	return 1;
}

static void target_clear(Target* t)
{
	for (int y = t->dirty.y0; y < t->dirty.y1; y++)
		memset(t->px + (size_t) y * t->w + t->dirty.x0, 0, (size_t) (t->dirty.x1 - t->dirty.x0) * 4);
	t->dirty.x0 = t->dirty.y0 = t->dirty.x1 = t->dirty.y1 = 0;
}

static void seam_begin(void)
{
	if (seam_open) return;
	Target* t = &tg[depth];
	static int rows_cap = 0;
	if (!target_size(&seam, t->w, t->h)) return;
	if (t->h > rows_cap)
	{
		seam_lo = realloc(seam_lo, t->h * sizeof(int));
		seam_hi = realloc(seam_hi, t->h * sizeof(int));
		for (int i = rows_cap; i < t->h; i++) { seam_lo[i] = INT_MAX; seam_hi[i] = 0; }
		rows_cap = t->h;
	}
	seam_box.x0 = seam_box.y0 = seam_box.x1 = seam_box.y1 = 0;
	seam_open = 1;
}

static void seam_end(void)
{
	if (!seam_open) return;
	seam_open = 0;
	Target* t = &tg[depth];
	for (int y = seam_box.y0; y < seam_box.y1; y++)
	{
		const int a = seam_lo[y], b = seam_hi[y];
		if (a >= b) continue;
		soft_span_src(t->px + (size_t) y * t->w + a, seam.px + (size_t) y * t->w + a, NULL, b - a);
		memset(seam.px + (size_t) y * t->w + a, 0, (size_t) (b - a) * 4);
		seam_lo[y] = INT_MAX; seam_hi[y] = 0;
	}
}

// ---------------------------------------------------------------------------
// Vertex styles
// ---------------------------------------------------------------------------
typedef struct { const float* colors; u32 first, count; } Override;   // draw_morph

static int paint_style(const WebGPURenderContext* ctx, Paint* p, u32 sx, u32 sy, const double dev[6], u32 cxid,
                       const Override* over)
{
	const u32 type = sx & 0xFFu, id = sy & 0xFFFFu;
	if (type == 0x00)
	{
		const float* c = NULL;
		if (over != NULL && id >= over->first && id - over->first < over->count) c = over->colors + 4 * (size_t) (id - over->first);
		else if (ctx->color_data != NULL && ((size_t) id + 1) * 16 <= ctx->color_data_size) c = (const float*) ctx->color_data + 4 * (size_t) id;
		if (c == NULL) return 0;
		paint_solid(p, c, cxid);
		return (p->solid >> 24) != 0 || blend_now != 0 || ctx->mask_capture_depth > 0;   // a clear fill still masks
	}
	if (type >= 0x40 && type <= 0x43)
	{
		const u32 mat = sy >> 16;
		if (mat >= n_mats) return 0;
		return paint_static_bitmap(p, ctx, id, dev, uninv_inv + 6 * (size_t) mat, !(type & 1), !(type & 2), cxid);
	}
	if (type >= 0x10 && type <= 0x13)
	{
		if (id >= n_mats || ((size_t) id + 1) * 1024 > ctx->gradient_data_size) return 0;
		if (!paint_map(p, dev, uninv_inv + 6 * (size_t) id, 1.0 / 32768.0, 0.5)) return 0;
		p->type = type == 0x10 ? P_LINEAR : type == 0x13 ? P_FOCAL : P_RADIAL;
		p->spread = (sx >> 8) & 3;
		if (type == 0x13)
		{
			float f = ((float) (sy >> 16) - 32768.0f) / 16384.0f;
			p->focal = f < -0.9765625f ? -0.9765625f : f > 0.9765625f ? 0.9765625f : f;
		}
		paint_ramp(p, (const uint8_t*) ctx->gradient_data + (size_t) id * 1024, cxid);
		return 1;
	}
	MISSING("vertex fill style");
	return 0;
}

// ---------------------------------------------------------------------------
// Transforms
// ---------------------------------------------------------------------------
static inline const float* xform_of(u32 id)
{
	return hairline_xform != NULL && id < hairline_xform_slots ? hairline_xform + (size_t) id * 16 : NULL;
}

// Local twips -> stage px, whole (not framed).
static int dev_affine(const WebGPURenderContext* ctx, u32 tid, double k[7], double* scale)
{
	if (!stroke_device_affine(ctx, tid, k, scale)) return 0;
	for (int i = 0; i < 6; i++) if (!isfinite(k[i])) return 0;
	return 1;
}

// Splits kd into a whole-pixel frame and k in sub-pixels relative to it.
static int scan_affine(const double kd[7], double k[7], int frame[2], int phase[2])
{
	lqs_stage_o[0] = 2.0 * (double) W * (1.0 + (double) hairline_stage[12]);
	lqs_stage_o[1] = 2.0 * (double) H * (1.0 - (double) hairline_stage[13]);
	frame[0] = frame[1] = phase[0] = phase[1] = 0;
	if (!(fabs(kd[2]) < 30000.0 && fabs(kd[5]) < 30000.0)) return 0;
	double f[7];
	memcpy(f, kd, sizeof(f));
	for (int c = 0; c < 2; c++)
	{
		const int q = (int) lqs_rhe(4.0 * f[2 + 3 * c] - lqs_stage_o[c]);
		frame[c] = q >> 2;
		phase[c] = q & 3;
		f[2 + 3 * c] -= frame[c];
	}
	for (int i = 0; i < 6; i++) k[i] = 4.0 * f[i];
	k[6] = f[6];
	return 1;
}

// Local -> stage px through the full matrix (perspective).
static void project(const float* m, float x, float y, double* X, double* Y)
{
	const float* p = hairline_stage;
	const double wx = (double) m[0] * x + (double) m[4] * y + m[12];
	const double wy = (double) m[1] * x + (double) m[5] * y + m[13];
	const double wz = (double) m[2] * x + (double) m[6] * y + m[14];
	const double ww = (double) m[3] * x + (double) m[7] * y + m[15];
	const double cx = p[0] * wx + p[4] * wy + p[8] * wz + p[12] * ww;
	const double cy = p[1] * wx + p[5] * wy + p[9] * wz + p[13] * ww;
	double cw = p[3] * wx + p[7] * wy + p[11] * wz + p[15] * ww;
	if (fabs(cw) < 1e-6) cw = 1e-6;
	*X = (cx / cw + 1.0) * 0.5 * W;
	*Y = (1.0 - cy / cw) * 0.5 * H;
}

// ---------------------------------------------------------------------------
// Triangles (text, shapes without a path, perspective)
// ---------------------------------------------------------------------------
// verts: 4 words each. If `paint` is NULL the style words choose it.
static void draw_soup(const WebGPURenderContext* ctx, const u32* verts, const float* xy, size_t n, const Paint* paint,
                      u32 tid, u32 cxid, const Override* over)
{
	static Geo g;
	static Paint own;
	const float* m = xform_of(tid);
	double kd[7], k[7], scale;
	int frame[2], phase[2];
	if (m == NULL) return;
	const int persp = m[3] != 0.0f || m[7] != 0.0f || (m[15] != 1.0f && m[15] != 0.0f);
	if (!persp && (!dev_affine(ctx, tid, kd, &scale) || !scan_affine(kd, k, frame, phase))) return;
	#define VX(i) (xy != NULL ? xy[2 * (i)] : ((const float*) (verts + 4 * (i)))[0])
	#define VY(i) (xy != NULL ? xy[2 * (i) + 1] : ((const float*) (verts + 4 * (i)))[1])
	size_t i = 0;
	while (i + 3 <= n)
	{
		size_t e = i + 3;
		u32 sx = 0, sy = 0;
		if (verts != NULL) { sx = verts[4 * i + 2]; sy = verts[4 * i + 3]; }
		if (!persp)
			while (e + 3 <= n && (verts == NULL || (verts[4 * e + 2] == sx && verts[4 * e + 3] == sy))) e += 3;
		if (ctx->mask_capture_depth > 0 && (sx & 0x80000000u)) { i = e; continue; }   // strokes do not mask
		geo_reset(&g);
		double dev[6];
		if (persp)
		{
			double X[3], Y[3];
			for (int v = 0; v < 3; v++) project(m, VX(i + v), VY(i + v), &X[v], &Y[v]);
			frame[0] = frame[1] = 0;
			scan_begin(0, 0);
			tri_edges(4 * X[0], 4 * Y[0], 4 * X[1], 4 * Y[1], 4 * X[2], 4 * Y[2]);
			// the paint's mapping, affine over this triangle
			const double x0 = VX(i), y0 = VY(i), x1 = VX(i + 1) - x0, y1 = VY(i + 1) - y0, x2 = VX(i + 2) - x0, y2 = VY(i + 2) - y0;
			const double det = x1 * y2 - x2 * y1;
			if (det == 0.0) { i = e; continue; }
			dev[0] = ((X[1] - X[0]) * y2 - (X[2] - X[0]) * y1) / det;
			dev[1] = ((X[2] - X[0]) * x1 - (X[1] - X[0]) * x2) / det;
			dev[2] = X[0] - dev[0] * x0 - dev[1] * y0;
			dev[3] = ((Y[1] - Y[0]) * y2 - (Y[2] - Y[0]) * y1) / det;
			dev[4] = ((Y[2] - Y[0]) * x1 - (Y[1] - Y[0]) * x2) / det;
			dev[5] = Y[0] - dev[3] * x0 - dev[4] * y0;
		}
		else
		{
			memcpy(dev, kd, 6 * sizeof(double));
			scan_begin(frame[0], frame[1]);
			for (size_t t = i; t < e; t += 3)
			{
				const float ax = VX(t), ay = VY(t), bx = VX(t + 1), by = VY(t + 1), cx = VX(t + 2), cy = VY(t + 2);
				tri_edges(k[0] * ax + k[1] * ay + k[2], k[3] * ax + k[4] * ay + k[5],
				          k[0] * bx + k[1] * by + k[2], k[3] * bx + k[4] * by + k[5],
				          k[0] * cx + k[1] * cy + k[2], k[3] * cx + k[4] * cy + k[5]);
			}
		}
		lqs_open_x = INT_MIN;
		const Paint* p = paint;
		if (p == NULL) p = paint_style(ctx, &own, sx, sy, dev, cxid, over) ? &own : NULL;
		if (p != NULL)
		{
			scan_spans(&g, 1);
			paint_spans(ctx, p, &g, 0, g.n, geo_box(&g, 0, g.n), frame[0], frame[1], 0);
		}
		i = e;
	}
	#undef VX
	#undef VY
}

// ---------------------------------------------------------------------------
// Shapes: run tables + span cache
// ---------------------------------------------------------------------------
typedef struct { u32 sx, sy; int stroke, layer; size_t a, n; SoftRect box; u32 vert, verts; } Run;   // verts != 0: triangles
typedef struct {
	u64 key; size_t offset, num; double k[4]; int phase[2];
	Run* run; int nrun; Geo geo; int frame[2]; int clipped; size_t bytes;
} Entry;
static Entry* cache[CACHE_SLOTS];
static size_t cache_bytes;
static int cache_n;

static void cache_flush(void)
{
	for (int i = 0; i < CACHE_SLOTS; i++)
		if (cache[i] != NULL)
		{
			free(cache[i]->run); free(cache[i]->geo.s); free(cache[i]->geo.cov); free(cache[i]);
			cache[i] = NULL;
		}
	cache_bytes = 0;
	cache_n = 0;
}

static u32 lower_vert(const u32* rows, u32 n, u32 stride, size_t vert)
{
	u32 lo = 0, hi = n;
	while (lo < hi)
	{
		const u32 mid = lo + (hi - lo) / 2;
		if (rows[(size_t) mid * stride] < vert) lo = mid + 1;
		else hi = mid;
	}
	return lo;
}

// Scans the shape at [offset, offset + num) into e.
static void build_entry(const WebGPURenderContext* ctx, Entry* e, const double kd[7], const double k[7], double scale)
{
	static Run* run = NULL; static size_t run_cap = 0;
	static Geo g;
	const u32* sd = (const u32*) ctx->shape_data;
	size_t nrun = 0, at = e->offset;
	const size_t end = e->offset + e->num;
	u32 fi = scan_fills != NULL ? lower_vert(&scan_fills[0][0], scan_fill_n, 6, at) : 0;
	u32 si = hairline_runs != NULL && scan_stroke_paths != NULL ? lower_vert(&hairline_runs[0][0], hairline_run_n, 5, at) : 0;
	const u32 fn = scan_fills != NULL ? scan_fill_n : 0;
	const u32 sn = hairline_runs != NULL && scan_stroke_paths != NULL ? hairline_run_n : 0;
	geo_reset(&g);
	#define NEW_RUN() (run = grow(run, &run_cap, nrun + 1, sizeof(Run)), memset(&run[nrun], 0, sizeof(Run)), &run[nrun++])
	while (at < end)
	{
		while (fi < fn && scan_fills[fi][0] < at) fi++;
		while (si < sn && hairline_runs[si][0] < at) si++;
		const size_t f = fi < fn ? scan_fills[fi][0] : (size_t) -1;
		const size_t s = si < sn ? hairline_runs[si][0] : (size_t) -1;
		const size_t first = f < s ? f : s;
		if (first != at)
		{
			// vertices no run covers: triangles, one Run per style
			const size_t stop = first < end ? first : end;
			while (at + 3 <= stop)
			{
				const u32 sx = sd[4 * at + 2], sy = sd[4 * at + 3];
				size_t q = at + 3;
				while (q + 3 <= stop && sd[4 * q + 2] == sx && sd[4 * q + 3] == sy) q += 3;
				Run* r = NEW_RUN();
				r->sx = sx; r->sy = sy; r->layer = -1; r->stroke = sx >> 31; r->vert = (u32) at; r->verts = (u32) (q - at);
				at = q;
			}
			at = stop;
			continue;
		}
		const size_t first_span = g.n;
		size_t len = 0;
		int ok = 0, stroke = 0, layer = -1;
		const u32 sx = sd[4 * at + 2], sy = sd[4 * at + 3];
		scan_begin(e->frame[0], e->frame[1]);
		if (f == at)
		{
			const u32* d = scan_fills[fi];
			len = d[1];
			layer = (int) (d[4] >> 16);
			ok = lqs_path(scan_paths + d[2], d[3], layer, d[4] & 0xFFFFu, k) && scan_spans(&g, (int) d[5]);
			fi++;
		}
		else
		{
			const u32* d = scan_stroke_paths[si];
			len = hairline_runs[si][1];
			stroke = 1;
			union { float f; u32 u; } x, y;
			x.u = d[2]; y.u = d[3];
			const double w_px = lowq_scan_run_width(si, kd, scale);
			const int u = (int) floor(4.0 * w_px + 0.5);
			const int hinted = hairline_run_flags != NULL && (hairline_run_flags[si] & 1u);
			const int Wd = hinted ? imax(u / 4, 1) : u <= 4 ? 1 : u == 8 ? 2 : u == 12 ? 3 : 0;
			const int pen = imax(Wd ? 4 * Wd : 2 * (u / 2), 4);
			lqs_snap = Wd; lqs_snap_pts = hinted;
			lqs_open_x = INT_MIN;
			ok = lqs_stroke(scan_paths + d[0], d[1], x.f, y.f, pen, d[4] & ~(u32) 0x40, k) && scan_spans(&g, 1);
			lqs_snap = 0; lqs_snap_pts = 0;
			si++;
		}
		if (len == 0 || len > end - at) len = end - at;
		Run* r = NEW_RUN();
		r->sx = sx; r->sy = sy; r->stroke = stroke; r->layer = stroke ? -1 : layer;
		if (ok) { r->a = first_span; r->n = g.n - first_span; r->box = geo_box(&g, first_span, g.n); }
		else { r->vert = (u32) at; r->verts = (u32) len; r->layer = -1; }
		at += len;
	}
	#undef NEW_RUN
	// Did the window cut anything? Then the entry holds only for nearby frames.
	const SoftRect b = geo_box(&g, 0, g.n);
	e->clipped = g.n != 0 && (b.x0 + e->frame[0] <= 1 - CLIP_EXTRA || b.y0 + e->frame[1] <= 1 - CLIP_EXTRA
	             || b.x1 + e->frame[0] >= W + CLIP_EXTRA - 1 || b.y1 + e->frame[1] >= H + CLIP_EXTRA - 1);
	e->nrun = (int) nrun;
	e->run = malloc((nrun ? nrun : 1) * sizeof(Run));
	e->geo.s = malloc((g.n ? g.n : 1) * sizeof(Span));
	e->geo.cov = malloc(g.ncov ? g.ncov : 1);
	if (e->run == NULL || e->geo.s == NULL || e->geo.cov == NULL) { e->nrun = 0; return; }
	if (nrun) memcpy(e->run, run, nrun * sizeof(Run));
	if (g.n) memcpy(e->geo.s, g.s, g.n * sizeof(Span));
	if (g.ncov) memcpy(e->geo.cov, g.cov, g.ncov);
	e->geo.n = e->geo.cap = g.n;
	e->geo.ncov = e->geo.capcov = g.ncov;
	e->bytes = sizeof(Entry) + nrun * sizeof(Run) + g.n * sizeof(Span) + g.ncov;
}

static void draw_static(const WebGPURenderContext* ctx, size_t offset, size_t num, u32 tid, u32 cxid)
{
	static int tables;
	static Paint p;
	const float* m = xform_of(tid);
	const u32* sd = (const u32*) ctx->shape_data;
	double kd[7], k[7], scale;
	int frame[2], phase[2];
	if (m == NULL) return;
	if (!tables) { tables = 1; scan_tables_init(); }
	const int persp = m[3] != 0.0f || m[7] != 0.0f || (m[15] != 1.0f && m[15] != 0.0f);
	if (persp || !dev_affine(ctx, tid, kd, &scale) || !(fabs(kd[0] * kd[4] - kd[1] * kd[3]) > 1e-12)
	    || !scan_affine(kd, k, frame, phase) || scan_paths == NULL)
	{
		draw_soup(ctx, sd + 4 * offset, NULL, num, NULL, tid, cxid, NULL);
		return;
	}
	const double lin[4] = { k[0], k[1], k[3], k[4] };
	u64 h = 1469598103934665603ull;
	#define MIX(v) (h = (h ^ (u64) (v)) * 1099511628211ull)
	MIX(offset); MIX(num); MIX(phase[0] | phase[1] << 4);
	for (int i = 0; i < 4; i++) { u64 b; memcpy(&b, &lin[i], 8); MIX(b); MIX(b >> 32); }
	#undef MIX
	u32 slot = (u32) (h >> 20) & (CACHE_SLOTS - 1);
	Entry* e = NULL;
	for (; cache[slot] != NULL; slot = (slot + 1) & (CACHE_SLOTS - 1))
	{
		Entry* c = cache[slot];
		if (c->key == h && c->offset == offset && c->num == num && c->phase[0] == phase[0] && c->phase[1] == phase[1]
		    && memcmp(c->k, lin, sizeof(lin)) == 0) { e = c; break; }
	}
	if (e != NULL && e->clipped && (abs(frame[0] - e->frame[0]) > CLIP_EXTRA - 2 || abs(frame[1] - e->frame[1]) > CLIP_EXTRA - 2))
	{
		cache_bytes -= e->bytes;
		free(e->run); free(e->geo.s); free(e->geo.cov);
		e->frame[0] = frame[0]; e->frame[1] = frame[1];
		build_entry(ctx, e, kd, k, scale);
		cache_bytes += e->bytes;
	}
	if (e == NULL)
	{
		if (cache_n >= CACHE_SLOTS * 3 / 4 || cache_bytes > CACHE_BYTES)
		{
			cache_flush();
			slot = (u32) (h >> 20) & (CACHE_SLOTS - 1);
		}
		e = calloc(1, sizeof(Entry));
		if (e == NULL) return;
		e->key = h; e->offset = offset; e->num = num;
		memcpy(e->k, lin, sizeof(lin));
		e->phase[0] = phase[0]; e->phase[1] = phase[1];
		e->frame[0] = frame[0]; e->frame[1] = frame[1];
		build_entry(ctx, e, kd, k, scale);
		cache[slot] = e;
		cache_n++;
		cache_bytes += e->bytes;
	}
	const int capturing = ctx->mask_capture_depth > 0;
	for (int i = 0; i < e->nrun; i++)
	{
		const Run* r = &e->run[i];
		if (capturing && r->stroke) continue;
		// fills of one layer lie beside each other: their edge pixels add up
		if (!seam_group)
		{
			if (seam_open && (r->layer < 0 || i == 0 || r->layer != e->run[i - 1].layer)) seam_end();
			if (!seam_open && !capturing && blend_now == 0 && r->layer >= 0 && i + 1 < e->nrun && e->run[i + 1].layer == r->layer)
				seam_begin();
		}
		else if (r->stroke && seam_open) { seam_end(); seam_begin(); }
		if (r->verts != 0)
			draw_soup(ctx, sd + 4 * (size_t) r->vert, NULL, r->verts, NULL, tid, cxid, NULL);
		else if (r->n != 0 && paint_style(ctx, &p, r->sx, r->sy, kd, cxid, NULL))
			paint_spans(ctx, &p, &e->geo, r->a, r->n, r->box, frame[0], frame[1], !r->stroke);
	}
	if (!seam_group) seam_end();
}

// The drawing-API path that the pending draw of `n` vertices stands for. 0 = use the triangles.
static int draw_pending(const WebGPURenderContext* ctx, u32 n, const Paint* paint, u32 sx, u32 sy, u32 tid, u32 cxid,
                        const Override* over)
{
	static Geo g;
	static Paint own;
	const float (*path)[3] = next.path;
	next.path = NULL;
	if (path == NULL || next.verts != n || next.n == 0 || path[0][0] != 5.0f) return 0;
	double kd[7], k[7], scale;
	int frame[2], phase[2];
	if (!dev_affine(ctx, tid, kd, &scale) || !(fabs(kd[0] * kd[4] - kd[1] * kd[3]) > 1e-12)
	    || !scan_affine(kd, k, frame, phase)) return 0;
	geo_reset(&g);
	scan_begin(frame[0], frame[1]);
	int ok;
	if (next.stroke)
	{
		if (ctx->mask_capture_depth > 0) return 1;   // strokes do not mask
		const u32 f = next.flags & 6u;
		const double s = f == 6u ? kd[6] : f == STROKE_FLAG_NO_VSCALE ? stroke_noscale_axis(20.0 * (kd[0] + kd[1]))
		               : f == STROKE_FLAG_NO_HSCALE ? stroke_noscale_axis(20.0 * (kd[3] + kd[4])) : scale;
		const double w_px = f == 0 ? stroke_scaled_px(next.decl, kd, 4) : next.decl * s / 20.0;
		const int u = (int) floor(4.0 * w_px + 0.5);
		const int hinted = next.flags & STROKE_FLAG_PIXEL_HINTING;
		const int Wd = hinted ? imax(u / 4, 1) : u <= 4 ? 1 : u == 8 ? 2 : u == 12 ? 3 : 0;
		const int pen = imax(Wd ? 4 * Wd : 2 * (u / 2), 4);
		lqs_snap = Wd; lqs_snap_pts = hinted != 0;
		lqs_open_x = INT_MIN;
		ok = lqs_stroke(path, next.n, path[0][1], path[0][2], pen, next.style & ~(u32) 0x40, k) && scan_spans(&g, 1);
		lqs_snap = 0; lqs_snap_pts = 0;
		if (seam_open) { seam_end(); seam_begin(); }
	}
	else ok = lqs_path(path, next.n, -1, 0, k) && scan_spans(&g, next.nonzero);
	if (!ok) return 0;
	const Paint* p = paint;
	if (p == NULL) p = paint_style(ctx, &own, sx, sy, kd, cxid, over) ? &own : NULL;
	if (p != NULL) paint_spans(ctx, p, &g, 0, g.n, geo_box(&g, 0, g.n), frame[0], frame[1], !next.stroke);
	return 1;
}

// Triangles of one paint, or the pending path they stand for.
static void draw_painted(const WebGPURenderContext* ctx, const float* xy, u32 n, const Paint* paint, u32 tid, u32 cxid)
{
	if (draw_pending(ctx, n, paint, 0, 0, tid, cxid, NULL)) return;
	draw_soup(ctx, NULL, xy, n, paint, tid, cxid, NULL);
}

// A local rect [x0, x1] x [y0, y1] in twips.
static void draw_quad(const WebGPURenderContext* ctx, float x0, float y0, float x1, float y1, const Paint* paint,
                      u32 tid, u32 cxid)
{
	static Geo g;
	double kd[7], k[7], scale;
	int frame[2], phase[2];
	const float* m = xform_of(tid);
	if (m != NULL && m[3] == 0.0f && m[7] == 0.0f && dev_affine(ctx, tid, kd, &scale)
	    && kd[1] == 0.0 && kd[3] == 0.0 && scan_affine(kd, k, frame, phase))
	{
		double ax = k[0] * x0 + k[2], bx = k[0] * x1 + k[2], ay = k[4] * y0 + k[5], by = k[4] * y1 + k[5];
		if (bx < ax) { const double t = ax; ax = bx; bx = t; }
		if (by < ay) { const double t = ay; ay = by; by = t; }
		scan_begin(frame[0], frame[1]);
		#define IN(v, a, b) (int) floor(fmin(fmax(v, a), b) + 0.5)
		geo_reset(&g);
		rect_spans(&g, IN(ax, lqs_x0, lqs_x1), IN(ay, lqs_y0, lqs_y1), IN(bx, lqs_x0, lqs_x1), IN(by, lqs_y0, lqs_y1));
		#undef IN
		paint_spans(ctx, paint, &g, 0, g.n, geo_box(&g, 0, g.n), frame[0], frame[1], 0);
		return;
	}
	const float xy[12] = { x0, y0, x1, y0, x0, y1, x1, y0, x1, y1, x0, y1 };
	draw_soup(ctx, NULL, xy, 6, paint, tid, cxid, NULL);
}

// ---------------------------------------------------------------------------
// The renderer's interface
// ---------------------------------------------------------------------------
extern double win_submit_ms;

WebGPURenderContext* render_webgpu_new(void)
{
	WebGPURenderContext* ctx = calloc(1, sizeof(*ctx));
	if (ctx == NULL) exit(EXIT_FAILURE);
	ctx->red = ctx->green = ctx->blue = 255;
	return ctx;
}

void render_webgpu_init(SWFAppContext* app_context, WebGPURenderContext* ctx)
{
	(void) app_context;
	// The window surface without a GPU texture behind it: nothing for a driver to reset.
	SDL_SetHint(SDL_HINT_FRAMEBUFFER_ACCELERATION, "0");
	if (!SDL_Init(SDL_INIT_VIDEO))
	{
		fprintf(stderr, "Failed to init SDL: %s\n", SDL_GetError());
		exit(EXIT_FAILURE);
	}
	const char* nodraw = getenv("BBR_NODRAW");
	ctx->window = SDL_CreateWindow("Burrito Bison Revenge", ctx->width, ctx->height,
	                               nodraw != NULL && nodraw[0] == '1' ? SDL_WINDOW_HIDDEN : 0);
	if (ctx->window == NULL)
	{
		fprintf(stderr, "Failed to make the window: %s\n", SDL_GetError());
		exit(EXIT_FAILURE);
	}

	const u32 slots = (u32) (ctx->transform_data_size / 64);
	hairline_xform_slots = slots + 65536;
	hairline_xform = calloc(hairline_xform_slots, 64);
	cxf_slots = (u32) (ctx->cxform_data_size / 80);
	const u32 given = cxf_slots;
	cxf_slots = (cxf_slots ? cxf_slots : 1) + 8192;
	cxf = calloc(cxf_slots, 80);
	cxf_identity = malloc(cxf_slots);
	if (hairline_xform == NULL || cxf == NULL || cxf_identity == NULL) exit(EXIT_FAILURE);
	if (slots) memcpy(hairline_xform, ctx->transform_data, (size_t) slots * 64);
	for (u32 i = 0; i < cxf_slots; i++)
	{
		float m[20];
		memset(m, 0, sizeof(m));
		m[0] = m[5] = m[10] = m[15] = 1.0f;
		if (i > 0 && i < given) memcpy(m, ctx->cxform_data + (size_t) i * 80, 80);
		render_webgpu_write_cxform(ctx, i, m);
	}

	n_mats = (u32) (ctx->uninv_mat_data_size / 64);
	uninv_inv = malloc((size_t) (n_mats ? n_mats : 1) * 6 * sizeof(float));
	for (u32 i = 0; i < n_mats; i++) invert_affine((const float*) ctx->uninv_mat_data + 16 * (size_t) i, uninv_inv + 6 * (size_t) i);

	static_verts = (u32) (ctx->shape_data_size / 16);
	static_gradients = (u32) (ctx->gradient_data_size / 1024);
	if (n_mats > static_gradients) static_gradients = n_mats;
	ctx->static_gradient_count = static_gradients;
	ctx->dynamic_gradient_capacity = 1u << 20;
	ctx->dynamic_vertex_base = static_verts;
	ctx->dynamic_color_base = (u32) (ctx->color_data_size / 16);
	ctx->xform_slot_count = hairline_xform_slots;
	ctx->cxform_slot_count = cxf_slots;
	if (ctx->stage_to_ndc != NULL) memcpy(hairline_stage, ctx->stage_to_ndc, sizeof(hairline_stage));
	ctx->renderer_ok = 1;
	fprintf(stderr, "soft renderer: drawing on the processor, %dx%d\n", ctx->width, ctx->height);
}

int render_webgpu_poll(SWFAppContext* app_context)
{
	extern int win_poll(SWFAppContext* app);
	return win_poll(app_context);
}

void render_webgpu_free(SWFAppContext* app_context, WebGPURenderContext* ctx)
{
	(void) app_context;
	if (ctx != NULL && ctx->window != NULL) SDL_DestroyWindow(ctx->window);
}

void render_webgpu_set_background(WebGPURenderContext* ctx, u8 r, u8 g, u8 b)
{
	ctx->red = r; ctx->green = g; ctx->blue = b;
}

// --- bitmaps ---------------------------------------------------------------
static void note_bitmap(u32 slot, const u8* pixels, u32 w, u32 h)
{
	if (slot >= mips_n)
	{
		size_t n = mips_n ? mips_n : 256;
		while (n <= slot) n *= 2;
		Mips* p = realloc(mips, n * sizeof(Mips));
		if (p == NULL) return;
		memset(p + mips_n, 0, (n - mips_n) * sizeof(Mips));
		mips = p; mips_n = n;
	}
	Mips* m = &mips[slot];
	if (m->mip != NULL)
	{
		for (int i = 0; i < 16; i++) free(m->mip[i]);
		free(m->mip);
		m->mip = NULL;
	}
	m->px = pixels; m->w = (int) w; m->h = (int) h;
}

void render_webgpu_upload_bitmap(WebGPURenderContext* ctx, const u8* pixels, size_t size, u32 w, u32 h)
{
	(void) size;
	if (ctx->bitmap_static_built || ctx->current_bitmap >= ctx->bitmap_count) return;
	note_bitmap((u32) ctx->current_bitmap++, pixels, w, h);
}

void render_webgpu_predeclare_bitmap(WebGPURenderContext* ctx, u32 slot, const u8* pixels, u32 w, u32 h)
{
	if (ctx->bitmap_static_built) return;
	note_bitmap(slot, pixels, w, h);
}

void render_webgpu_finalize_bitmaps(WebGPURenderContext* ctx) { ctx->bitmap_static_built = 1; }
int render_webgpu_fit_dynamic_bitmap(WebGPURenderContext* ctx, u32 w, u32 h) { (void) ctx; (void) w; (void) h; return 1; }

// --- the frame -------------------------------------------------------------
void render_webgpu_upload_stage_transform(WebGPURenderContext* ctx, const float matrix[16])
{
	(void) ctx;
	memcpy(hairline_stage, matrix, sizeof(hairline_stage));
}

void render_webgpu_open_pass(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
	if (W != ctx->width || H != ctx->height)
	{
		W = ctx->width; H = ctx->height;
		for (int i = 0; i < MASK_MAX; i++) { free(mask[i].m); mask[i].m = NULL; }
		cache_flush();
	}
	depth = 0; lost_depth = 0;
	Target* t = &tg[0];
	if (!target_size(t, W, H)) return;
	t->ox = t->oy = t->mask_base = 0;
	const uint32_t bg = 0xFF000000u | ctx->red | (uint32_t) ctx->green << 8 | (uint32_t) ctx->blue << 16;
	for (size_t i = 0; i < (size_t) W * H; i++) t->px[i] = bg;
	t->dirty.x0 = t->dirty.y0 = 0; t->dirty.x1 = W; t->dirty.y1 = H;
	mask_top = 0;
	ctx->mask_ref = 0;
	ctx->mask_capture_depth = 0;
	ctx->dynamic_rect_count = 0;
	ctx->dynamic_vertex_used = 0;
	ctx->dynamic_gradient_used = 0;
	blend_now = 0; filter_pad = 0; blur.on = 0; shift_x = shift_y = 0; seam_group = 0; seam_end();
	group_m = 1.0f; group_o = 0.0f;
	cm_keep_empty = 0; cm_bias.x0 = cm_bias.y0 = cm_bias.x1 = cm_bias.y1 = 0;
	next.path = NULL;
	if (ctx->stage_to_ndc != NULL) memcpy(hairline_stage, ctx->stage_to_ndc, sizeof(hairline_stage));
}

void render_webgpu_close_pass(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok || ctx->window == NULL || tg[0].px == NULL) return;
	const char* nodraw = getenv("BBR_NODRAW");
	if (nodraw != NULL && nodraw[0] == '1') return;
	const u64 t0 = SDL_GetPerformanceCounter();
	SDL_Surface* to = SDL_GetWindowSurface(ctx->window);
	SDL_Surface* from = to != NULL ? SDL_CreateSurfaceFrom(tg[0].w, tg[0].h, SDL_PIXELFORMAT_XBGR8888, tg[0].px, tg[0].w * 4) : NULL;
	if (from == NULL)
	{
		static int said;
		if (!said) { said = 1; fprintf(stderr, "soft renderer: cannot show the frame: %s\n", SDL_GetError()); }
		return;
	}
	SDL_SetSurfaceBlendMode(from, SDL_BLENDMODE_NONE);
	if (to->w == from->w && to->h == from->h) SDL_BlitSurface(from, NULL, to, NULL);
	else SDL_BlitSurfaceScaled(from, NULL, to, NULL, SDL_SCALEMODE_LINEAR);   // the mouse maps the whole window
	SDL_DestroySurface(from);
	SDL_UpdateWindowSurface(ctx->window);
	win_submit_ms += (double) (SDL_GetPerformanceCounter() - t0) * 1000.0 / (double) SDL_GetPerformanceFrequency();
}

// --- transforms ------------------------------------------------------------
void render_webgpu_write_transform(WebGPURenderContext* ctx, u32 id, const float composed[16])
{
	(void) ctx;
	if (hairline_xform != NULL && id < hairline_xform_slots) memcpy(hairline_xform + (size_t) id * 16, composed, 64);
}

void render_webgpu_write_cxform(WebGPURenderContext* ctx, u32 slot, const float cx[20])
{
	(void) ctx;
	if (cxf == NULL || slot >= cxf_slots) return;
	memcpy(cxf + (size_t) slot * 20, cx, 80);
	int same = cx[0] == 1.0f && cx[5] == 1.0f && cx[10] == 1.0f && cx[15] == 1.0f;
	for (int i = 16; i < 20; i++) same = same && cx[i] == 0.0f;
	cxf_identity[slot] = (uint8_t) same;
}

void render_webgpu_compose_text_transforms(WebGPURenderContext* ctx, const char* transform_data, u32 place_id,
                                           u32 glyph_start, size_t count)
{
	const float* all = (const float*) transform_data;
	if (all == NULL || !ctx->renderer_ok) return;
	const float* P = all + (size_t) place_id * 16;
	for (size_t i = 0; i < count; i++)
	{
		const float* G = all + (size_t) (glyph_start + i) * 16;
		float out[16];
		for (int col = 0; col < 4; col++)
			for (int row = 0; row < 4; row++)
			{
				float s = 0.0f;
				for (int k = 0; k < 4; k++) s += P[k * 4 + row] * G[col * 4 + k];
				out[col * 4 + row] = s;
			}
		const float x = P[0] * G[12] + P[4] * G[13], y = P[1] * G[12] + P[5] * G[13];
		if (isfinite(x) && isfinite(y)) { out[12] = rintf(x) + P[12]; out[13] = rintf(y) + P[13]; }
		render_webgpu_write_transform(ctx, glyph_start + (u32) i, out);
	}
}

// --- drawing ---------------------------------------------------------------
void render_webgpu_draw_shape(WebGPURenderContext* ctx, size_t offset, size_t num_verts, u32 tid, u32 cxid)
{
	if (!ctx->renderer_ok || num_verts == 0 || ctx->shape_data == NULL) return;
	next.path = NULL;
	if (offset >= static_verts || num_verts > static_verts - offset) { MISSING("draw_shape outside the static vertices"); return; }
	draw_static(ctx, offset, num_verts, tid, cxid);
}

void render_webgpu_draw_tris(WebGPURenderContext* ctx, const float* xy, u32 n, float r, float g, float b, float a,
                             u32 tid, u32 cxid)
{
	static Paint p;
	if (!ctx->renderer_ok || n == 0 || xy == NULL) return;
	const float c[4] = { r, g, b, a };
	paint_solid(&p, c, cxid);
	draw_painted(ctx, xy, n, &p, tid, cxid);
}

void render_webgpu_draw_text_tris(WebGPURenderContext* ctx, const float* xy, u32 n, float r, float g, float b, float a,
                                  u32 tid, u32 cxid)
{
	render_webgpu_draw_tris(ctx, xy, n, r, g, b, a, tid, cxid);
}

void render_webgpu_draw_gradient_tris(WebGPURenderContext* ctx, const float* xy, u32 n, u8 type, u8 spread,
                                      u8 interpolation, float focal, const u8* ramp, const float* matrix,
                                      u32 tid, u32 cxid)
{
	static Paint p;
	(void) interpolation;
	if (!ctx->renderer_ok || n == 0 || xy == NULL || ramp == NULL || matrix == NULL) return;
	ctx->dynamic_gradient_used++;
	double kd[7], scale;
	float inv[6];
	invert_affine(matrix, inv);
	if (!dev_affine(ctx, tid, kd, &scale) || !paint_map(&p, kd, inv, 1.0 / 32768.0, 0.5)) { next.path = NULL; return; }
	p.type = type == 0x10 ? P_LINEAR : type == 0x13 ? P_FOCAL : P_RADIAL;
	p.spread = spread;
	p.focal = focal < -0.9765625f ? -0.9765625f : focal > 0.9765625f ? 0.9765625f : focal;
	paint_ramp(&p, ramp, cxid);
	draw_painted(ctx, xy, n, &p, tid, cxid);
}

void render_webgpu_draw_bitmap_tris(WebGPURenderContext* ctx, const float* xy, u32 n, const uint32_t* argb, u32 w, u32 h,
                                    const float* m6, int repeat, int smooth, u32 tid, u32 cxid)
{
	static Paint p;
	if (!ctx->renderer_ok || n == 0 || xy == NULL || argb == NULL || w == 0 || h == 0 || m6 == NULL) return;
	double kd[7], scale;
	const double det = (double) m6[0] * m6[3] - (double) m6[1] * m6[2];
	if (det == 0.0 || !dev_affine(ctx, tid, kd, &scale)) { next.path = NULL; return; }
	// user matrix: bitmap px -> local px; the paint wants local twips -> bitmap px
	float inv[6];
	const double ai = m6[3] / det, bi = -m6[1] / det, ci = -m6[2] / det, di = m6[0] / det;
	inv[0] = (float) (ai / 20.0); inv[1] = (float) (bi / 20.0); inv[2] = (float) (ci / 20.0); inv[3] = (float) (di / 20.0);
	inv[4] = (float) -(ai * m6[4] + ci * m6[5]); inv[5] = (float) -(bi * m6[4] + di * m6[5]);
	paint_bitmap(&p, argb, (int) w, (int) h, repeat, smooth, 1, cxid);
	if (!paint_map(&p, kd, inv, 1.0, 0.0)) { next.path = NULL; return; }
	paint_finish_bitmap(&p);
	draw_painted(ctx, xy, n, &p, tid, cxid);
}

// pixels `src` (w x h) over the local rect at (x, y) of size dw x dh px.
static void bitmap_rect(WebGPURenderContext* ctx, const uint32_t* src, u32 w, u32 h, u32 dw, u32 dh, float x, float y,
                        int smooth, u32 tid, u32 cxid)
{
	static Paint p;
	if (!ctx->renderer_ok || src == NULL || w == 0 || h == 0 || dw == 0 || dh == 0) return;
	next.path = NULL;
	double kd[7], scale;
	const float sx = (float) w / ((float) dw * 20.0f), sy = (float) h / ((float) dh * 20.0f);
	const float inv[6] = { sx, 0, 0, sy, -x * sx, -y * sy };
	paint_bitmap(&p, src, (int) w, (int) h, 0, smooth, 1, cxid);
	if (dev_affine(ctx, tid, kd, &scale))
	{
		if (!paint_map(&p, kd, inv, 1.0, 0.0)) return;
		paint_finish_bitmap(&p);
	}
	else
	{
		// perspective: one mapping from the rect's first three corners
		const float* m = xform_of(tid);
		if (m == NULL) return;
		double X0, Y0, X1, Y1, X2, Y2;
		project(m, x, y, &X0, &Y0);
		project(m, x + dw * 20.0f, y, &X1, &Y1);
		project(m, x, y + dh * 20.0f, &X2, &Y2);
		const double a = (X1 - X0) / (dw * 20.0), c = (X2 - X0) / (dh * 20.0), b = (Y1 - Y0) / (dw * 20.0), d = (Y2 - Y0) / (dh * 20.0);
		const double dev[6] = { a, c, X0 - a * x - c * y, b, d, Y0 - b * x - d * y };
		if (!paint_map(&p, dev, inv, 1.0, 0.0)) return;
	}
	draw_quad(ctx, x, y, x + dw * 20.0f, y + dh * 20.0f, &p, tid, cxid);
}

void render_webgpu_draw_bitmap_quad(WebGPURenderContext* ctx, const uint32_t* argb, u32 w, u32 h, float x, float y,
                                    u32 tid, u32 cxid)
{
	bitmap_rect(ctx, argb, w, h, w, h, x, y, 0, tid, cxid);
}

void render_webgpu_draw_bitmap_quad_scaled(WebGPURenderContext* ctx, const uint32_t* argb, u32 w, u32 h, u32 dw, u32 dh,
                                           float x, float y, u32 tid, u32 cxid)
{
	bitmap_rect(ctx, argb, w, h, dw, dh, x, y, 0, tid, cxid);
}

void render_webgpu_draw_bitmap_object(WebGPURenderContext* ctx, const uint32_t* argb, u32 w, u32 h, int smooth, int kind,
                                      uint64_t version, u32 tid, u32 cxid)
{
	double k[7], scale;
	float x = 0.0f, y = 0.0f;
	(void) version;
	if (!ctx->renderer_ok || argb == NULL || w == 0 || h == 0) return;
	if (kind == BITMAP_KIND_LOADED) smooth = 0;
	const int copied = kind == BITMAP_KIND_ATTACHED || kind == BITMAP_KIND_ATTACHED_OPAQUE;
	if (dev_affine(ctx, tid, k, &scale) && fabs(20.0 * k[0] - 1.0) < 1e-5 && fabs(20.0 * k[4] - 1.0) < 1e-5
	    && fabs(k[1]) < 1e-7 && fabs(k[3]) < 1e-7)
	{
		const double fx = floor(k[2] + 0.5) - k[2], fy = floor(k[5] + 0.5) - k[5];
		if (copied || (fabs(fx) < 1e-3 && fabs(fy) < 1e-3))
		{
			smooth = 0;
			x = (float) (20.0 * fx); y = (float) (20.0 * fy);
		}
	}
	bitmap_rect(ctx, argb, w, h, w, h, x, y, smooth, tid, cxid);
}

void render_webgpu_draw_bitmap_quad_turned(WebGPURenderContext* ctx, const uint32_t* argb, u32 w, u32 h, float x, float y,
                                           u32 tid, u32 cxid)
{
	if (!ctx->renderer_ok || argb == NULL || w == 0 || h == 0) return;
	const u32 pw = w + 4, ph = h + 4;
	uint32_t* px = calloc((size_t) pw * ph, 4);
	if (px == NULL) return;
	for (u32 j = 0; j < h; j++) memcpy(px + (size_t) (j + 2) * pw + 2, argb + (size_t) j * w, (size_t) w * 4);
	bitmap_rect(ctx, px, pw, ph, pw, ph, x - 40.0f, y - 40.0f, 1, tid, cxid);
	free(px);
}

void render_webgpu_draw_texture_quad(WebGPURenderContext* ctx, WGPUTexture src, u32 sx, u32 sy, u32 w, u32 h, float x, float y)
{
	(void) ctx; (void) src; (void) sx; (void) sy; (void) w; (void) h; (void) x; (void) y;
	MISSING("render_webgpu_draw_texture_quad");
}

void render_webgpu_draw_rect_ex(WebGPURenderContext* ctx, float x, float y, float w, float h, float r, float g, float b,
                                float a, u32 tid, u32 cxid, u32 style_flags)
{
	static Paint p;
	(void) style_flags;
	if (!ctx->renderer_ok) return;
	next.path = NULL;
	const float c[4] = { r, g, b, a };
	paint_solid(&p, c, cxid);
	draw_quad(ctx, x, y, x + w, y + h, &p, tid, cxid);
}

void render_webgpu_draw_rect(WebGPURenderContext* ctx, float x, float y, float w, float h, float r, float g, float b,
                             float a, u32 tid, u32 cxid)
{
	render_webgpu_draw_rect_ex(ctx, x, y, w, h, r, g, b, a, tid, cxid, 0);
}

void render_webgpu_draw_selection_box(WebGPURenderContext* ctx, float x, float y, float w, float h, float r, float g,
                                      float b, u32 tid, u32 cxid)
{
	render_webgpu_draw_rect_ex(ctx, x, y, w, h, r, g, b, 1.0f, tid, cxid, 0);
}

int render_webgpu_draw_cov_runs(WebGPURenderContext* ctx, const float* xywh, const u16* pal_idx, u32 n_runs,
                                const float* pal, u32 n_pal, u32 tid, u32 cxid)
{
	static Paint p;
	if (!ctx->renderer_ok) return 0;
	if (n_runs == 0) return 1;
	if (n_pal == 0 || xywh == NULL || pal_idx == NULL || pal == NULL) return 0;
	for (u32 i = 0; i < n_runs; i++)
	{
		const float* q = xywh + 4 * (size_t) i;
		paint_solid(&p, pal + 4 * (size_t) (pal_idx[i] < n_pal ? pal_idx[i] : 0), cxid);
		draw_quad(ctx, q[0], q[1], q[0] + q[2], q[1] + q[3], &p, tid, cxid);
	}
	return 1;
}

void render_webgpu_draw_border(WebGPURenderContext* ctx, const float p[8], float r, float g, float b, float a,
                               u32 tid, u32 cxid)
{
	float path[5][3], soup[24][2];
	const float px = 20.0f / (ctx->stage_scale > 0.0f ? ctx->stage_scale : 1.0f);
	for (int i = 0; i < 5; i++)
	{
		const float* c = p + 2 * ((i + 3) & 3);
		path[i][0] = i == 0 ? 5.0f : 2.0f;
		path[i][1] = c[0]; path[i][2] = c[1];
	}
	for (int i = 0; i < 4; i++)
	{
		const float *f = path[i], *t = path[i + 1];
		const float dx = t[1] - f[1], dy = t[2] - f[2], len = sqrtf(dx * dx + dy * dy);
		const float ux = len > 0.0f ? 0.5f * px * dx / len : 0.0f, uy = len > 0.0f ? 0.5f * px * dy / len : 0.0f;
		const float x0 = f[1] + 0.5f * px - ux, y0 = f[2] + 0.5f * px - uy, x1 = t[1] + 0.5f * px + ux, y1 = t[2] + 0.5f * px + uy;
		const float q[6][2] = { { x0 + uy, y0 - ux }, { x1 + uy, y1 - ux }, { x1 - uy, y1 + ux },
		                        { x0 + uy, y0 - ux }, { x1 - uy, y1 + ux }, { x0 - uy, y0 + ux } };
		memcpy(soup[6 * i], q, sizeof(q));
	}
	render_webgpu_lowq_stroke_path(ctx, (const float (*)[3]) path, 5, 20.0, STROKE_FLAG_NO_HSCALE | STROKE_FLAG_NO_VSCALE, 0, 24);
	render_webgpu_draw_tris(ctx, soup[0], 24, r, g, b, a, tid, cxid);
	next.path = NULL;
}

void render_webgpu_draw_morph(WebGPURenderContext* ctx, size_t start, size_t num, const u32* sv, const float* end_xy,
                              float t, u32 color_start, u32 color_count, const float* colors, u32 tid, u32 cxid)
{
	static u32* v = NULL; static size_t cap = 0;
	(void) start;
	if (!ctx->renderer_ok || num == 0 || sv == NULL || end_xy == NULL) return;
	next.path = NULL;
	v = grow(v, &cap, num * 4, sizeof(u32));
	for (size_t i = 0; i < num; i++)
	{
		float s[2], o[2];
		memcpy(s, sv + 4 * i, sizeof(s));
		o[0] = s[0] + t * (end_xy[2 * i] - s[0]);
		o[1] = s[1] + t * (end_xy[2 * i + 1] - s[1]);
		memcpy(v + 4 * i, o, sizeof(o));
		v[4 * i + 2] = sv[4 * i + 2];
		v[4 * i + 3] = sv[4 * i + 3];
	}
	const Override over = { colors, color_start, color_count };
	draw_soup(ctx, v, NULL, num, NULL, tid, cxid, color_count > 0 ? &over : NULL);
}

// --- morph shapes by their paths (code of the normal renderer) -------------
#define MAX_DYNAMIC_RECTS 4096
#define dyn_vtx_limit (1u << 22)
#define hqs_on() 1

#include "soft_morph_gen_a.h"

static void morph_draw_bitmap(WebGPURenderContext* ctx, const float* xy, u32 n, u32 type, u32 slot, const double m[6],
                              u32 transform_id, u32 cxform_id)
{
	static Paint p;
	const float fwd[16] = { (float) m[0], (float) m[1], 0, 0, (float) m[2], (float) m[3], 0, 0, 0, 0, 1, 0,
	                        (float) m[4], (float) m[5], 0, 1 };
	float inv[6];
	double kd[7], scale;
	invert_affine(fwd, inv);
	if (!dev_affine(ctx, transform_id, kd, &scale)
	    || !paint_static_bitmap(&p, ctx, slot & 0xFFFFu, kd, inv, !(type & 1), !(type & 2), cxform_id))
	{
		next.path = NULL;
		return;
	}
	draw_painted(ctx, xy, n, &p, transform_id, cxform_id);
}

#include "soft_morph_gen_b.h"

void render_webgpu_hq_group(WebGPURenderContext* ctx, int open)
{
	if (!ctx->renderer_ok) return;
	if (open)
	{
		if (!seam_open && ctx->mask_capture_depth == 0 && blend_now == 0) seam_begin();
		seam_group = seam_open;
	}
	else
	{
		seam_group = 0;
		seam_end();
	}
}

void render_webgpu_lowq_fill_path(WebGPURenderContext* ctx, const float (*path)[3], u32 n, int nonzero, u32 vertex_count)
{
	(void) ctx;
	next.path = path; next.n = n; next.verts = vertex_count; next.stroke = 0; next.nonzero = nonzero;
}

void render_webgpu_lowq_stroke_path(WebGPURenderContext* ctx, const float (*path)[3], u32 n, double decl_twips, u32 flags,
                                    u32 style, u32 vertex_count)
{
	(void) ctx;
	next.path = path; next.n = n; next.verts = vertex_count; next.stroke = 1;
	next.decl = decl_twips; next.flags = flags; next.style = style;
}

// --- masks -----------------------------------------------------------------
static void mask_clear(Mask* k)
{
	for (int y = k->box.y0; y < k->box.y1; y++) memset(k->m + (size_t) y * W + k->box.x0, 0, (size_t) (k->box.x1 - k->box.x0));
	k->box.x0 = k->box.y0 = k->box.x1 = k->box.y1 = 0;
}

void render_webgpu_begin_clip_mask(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
	if (ctx->mask_capture_depth++ > 0) return;
	seam_group = 0;
	seam_end();
	if (mask_top >= MASK_MAX) { MISSING("more than 64 nested masks"); return; }
	Mask* k = &mask[mask_top];
	if (k->m == NULL)
	{
		k->m = calloc((size_t) W, (size_t) H);
		k->box.x0 = k->box.y0 = k->box.x1 = k->box.y1 = 0;
	}
	else mask_clear(k);
}

void render_webgpu_end_clip_mask(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok || ctx->mask_capture_depth == 0) return;
	if (--ctx->mask_capture_depth > 0) return;
	if (mask_top >= MASK_MAX || mask[mask_top].m == NULL) return;
	Mask* k = &mask[mask_top];
	if (mask_top > tg[depth].mask_base)
	{
		const Mask* o = &mask[mask_top - 1];
		for (int y = k->box.y0; y < k->box.y1; y++)
		{
			uint8_t* a = k->m + (size_t) y * W;
			const uint8_t* b = o->m + (size_t) y * W;
			for (int x = k->box.x0; x < k->box.x1; x++) a[x] = (uint8_t) div255((u32) a[x] * b[x]);
		}
	}
	mask_top++;
	ctx->mask_ref = (u32) (mask_top - tg[depth].mask_base);
}

u32 render_webgpu_clip_ref(WebGPURenderContext* ctx) { return ctx->mask_ref; }

void render_webgpu_restore_clip(WebGPURenderContext* ctx, u32 ref)
{
	if (!ctx->renderer_ok || ctx->mask_capture_depth > 0) return;
	if (ref > ctx->mask_ref) ref = ctx->mask_ref;
	mask_top = tg[depth].mask_base + (int) ref;
	ctx->mask_ref = ref;
}

void render_webgpu_end_clip(WebGPURenderContext* ctx)
{
	if (ctx->mask_capture_depth > 0 || ctx->mask_ref == 0) return;
	render_webgpu_restore_clip(ctx, ctx->mask_ref - 1);
}

// --- offscreen passes, filters, blending -----------------------------------
void render_webgpu_suspend_pass(WebGPURenderContext* ctx) { (void) ctx; seam_group = 0; seam_end(); }
void render_webgpu_resume_pass(WebGPURenderContext* ctx) { (void) ctx; }
void render_webgpu_resume_pass_filtered(WebGPURenderContext* ctx) { (void) ctx; }

void render_webgpu_set_filter_pad(WebGPURenderContext* ctx, double growth_px)
{
	(void) ctx;
	filter_pad = growth_px > 0 ? (growth_px < PAD_MAX ? (int) ceil(growth_px) : PAD_MAX) : 0;
}

void render_webgpu_begin_offscreen_pass(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
	seam_group = 0;
	seam_end();
	const int pad = (filter_pad + 1) & ~1;   // even: the colour matrix pairs columns
	filter_pad = 0;
	if (lost_depth > 0 || depth + 1 >= DEPTH_MAX) { lost_depth++; return; }
	Target* t = &tg[depth + 1];
	if (!target_size(t, W + 2 * pad, H + 2 * pad)) { lost_depth++; return; }
	target_clear(t);
	t->ox = t->oy = pad;
	t->mask_base = mask_top;
	t->ref = ctx->mask_ref;
	t->cap_depth = ctx->mask_capture_depth;
	ctx->mask_ref = 0;
	ctx->mask_capture_depth = 0;
	depth++;
}

void render_webgpu_end_offscreen_pass(WebGPURenderContext* ctx)
{
	if (!ctx->renderer_ok) return;
	seam_group = 0;
	seam_end();
	if (lost_depth > 0) { lost_depth--; return; }
	if (depth == 0) return;
	mask_top = tg[depth].mask_base;
	ctx->mask_ref = tg[depth].ref;
	ctx->mask_capture_depth = tg[depth].cap_depth;
	depth--;
}

// The layer finished last at this depth: what filters and composites work on.
static inline Target* finished(void)
{
	return lost_depth == 0 && depth + 1 < DEPTH_MAX && tg[depth + 1].px != NULL ? &tg[depth + 1] : NULL;
}

static inline SoftImg view(const Target* t, SoftRect r)
{
	const SoftImg v = { t->px + (size_t) r.y0 * t->w + r.x0, r.x1 - r.x0, r.y1 - r.y0, t->w };
	return v;
}

static inline SoftRect grown(const Target* t, SoftRect r, int by)
{
	const SoftRect all = { 0, 0, t->w, t->h };
	if (rect_empty(r)) return r;
	r.x0 = (r.x0 - by) & ~1; r.y0 -= by; r.x1 += by; r.y1 += by;
	return rect_cut(r, all);
}

static inline int blur_margin(float bx, float by, int quality)
{
	const float b = bx > by ? bx : by;
	return b <= 1.0f ? 1 : imin(quality * (int) ceilf((fminf(b, 255.0f) - 1.0f) / 2.0f) + 1, 512);
}

// A blur asked for and not yet needed by anything else (glow and shadow blur their own copy).
static void flush_blur(void)
{
	Target* f = finished();
	if (!blur.on) return;
	blur.on = 0;
	if (f == NULL || rect_empty(f->dirty) || blur.quality <= 0) return;
	const SoftRect r = grown(f, f->dirty, blur_margin(blur.bx, blur.by, blur.quality));
	SoftImg v = view(f, r);
	soft_blur(&v, blur.bx, blur.by, blur.quality);
	f->dirty = r;
}

// Lays `src` (its dirty box) on the current target.
static void lay(WebGPURenderContext* ctx, const Target* src, int mode, float alpha, int off_x, int off_y,
                const SoftCx* cx)
{
	static uint32_t* copy = NULL; static size_t copy_cap = 0;
	Target* t = &tg[depth];
	if (lost_depth > 0 || rect_empty(src->dirty)) return;
	SoftRect from = src->dirty;
	SoftImg s = view(src, from);
	// stage px of the source view's first pixel
	const int sx = from.x0 - src->ox + off_x, sy = from.y0 - src->oy + off_y;
	SoftRect clip = { sx + t->ox, sy + t->oy, sx + t->ox + s.w, sy + t->oy + s.h };
	const SoftRect all = { 0, 0, t->w, t->h };
	clip = rect_cut(clip, all);
	const uint8_t* m = NULL;
	if (mask_top > t->mask_base)
	{
		const Mask* k = &mask[mask_top - 1];
		const SoftRect stage = { t->ox, t->oy, t->ox + W, t->oy + H };
		const SoftRect box = { k->box.x0 + t->ox, k->box.y0 + t->oy, k->box.x1 + t->ox, k->box.y1 + t->oy };
		clip = rect_cut(rect_cut(clip, stage), box);
		if (!rect_empty(clip)) m = k->m + (size_t) (clip.y0 - t->oy) * W + (clip.x0 - t->ox);
	}
	if (rect_empty(clip)) return;
	if (cx != NULL)
	{
		copy = grow(copy, &copy_cap, (size_t) s.w * s.h, 4);
		for (int y = 0; y < s.h; y++)
		{
			memcpy(copy + (size_t) y * s.w, s.px + (size_t) y * s.stride, (size_t) s.w * 4);
			soft_cx_span(copy + (size_t) y * s.w, s.w, cx);
		}
		s.px = copy; s.stride = s.w;
	}
	SoftImg d = { t->px, t->w, t->h, t->w };
	soft_blend(&d, &s, sx + t->ox, sy + t->oy, clip, mode, alpha, m, W);
	rect_join(&t->dirty, clip);
}

// The pending group alpha (alpha' = m a + o), applied to the next layer laid.
static void lay_group(WebGPURenderContext* ctx, const Target* src, int mode)
{
	const float m = group_m, o = group_o;
	group_m = 1.0f; group_o = 0.0f;
	if (o != 0.0f)
	{
		const SoftCx cx = { { 1, 1, 1, m }, { 0, 0, 0, o } };
		lay(ctx, src, mode, 1.0f, 0, 0, &cx);
	}
	else lay(ctx, src, mode, clamp01(m), 0, 0, NULL);
}

void render_webgpu_set_group_alpha(WebGPURenderContext* ctx, float ga)
{
	(void) ctx;
	group_m = ga <= 0.0f ? 1.0f : ga > 1.0f ? 1.0f : ga;
	group_o = 0.0f;
}

void render_webgpu_set_group_alpha_row(WebGPURenderContext* ctx, float m, float o)
{
	(void) ctx;
	group_m = m; group_o = o;
}

void render_webgpu_composite_filtered(WebGPURenderContext* ctx, float ox, float oy, float r, float g, float b, float a)
{
	flush_blur();
	Target* f = finished();
	if (!ctx->renderer_ok || f == NULL) return;
	const SoftCx cx = { { 0, 0, 0, a }, { r, g, b, 0 } };
	const int plain = r == 0.0f && g == 0.0f && b == 0.0f && a == 0.0f;
	lay(ctx, f, 1, 1.0f, (int) lrintf(ox * W * 0.5f), (int) lrintf(-oy * H * 0.5f), plain ? NULL : &cx);
}

void render_webgpu_composite_filtered_alpha(WebGPURenderContext* ctx, float ga)
{
	flush_blur();
	Target* f = finished();
	if (ctx->renderer_ok && f != NULL && ga > 0.0f) lay(ctx, f, 1, clamp01(ga), 0, 0, NULL);
}

void render_webgpu_composite_filtered_group(WebGPURenderContext* ctx)
{
	flush_blur();
	Target* f = finished();
	if (ctx->renderer_ok && f != NULL) lay_group(ctx, f, 1);
}

// Copies the finished layer (pixels of its dirty box).
static void copy_target(Target* to, const Target* from)
{
	if (!target_size(to, from->w, from->h)) return;
	target_clear(to);
	for (int y = from->dirty.y0; y < from->dirty.y1; y++)
		memcpy(to->px + (size_t) y * to->w + from->dirty.x0, from->px + (size_t) y * from->w + from->dirty.x0,
		       (size_t) (from->dirty.x1 - from->dirty.x0) * 4);
	to->dirty = from->dirty;
	to->ox = from->ox; to->oy = from->oy;
}

void render_webgpu_snapshot_filter_source(WebGPURenderContext* ctx)
{
	flush_blur();
	Target* f = finished();
	if (ctx->renderer_ok && f != NULL) copy_target(&snap[depth], f);
}

void render_webgpu_run_blur(WebGPURenderContext* ctx, float bx, float by, u8 quality, float strength, float r, float g,
                            float b, float a, int colorize)
{
	(void) strength; (void) r; (void) g; (void) b; (void) a;
	if (!ctx->renderer_ok) return;
	if (colorize) MISSING("colorizing blur");
	flush_blur();
	if (bx <= 1.0f && by <= 1.0f) bx = by = 1.0f;
	blur.on = 1; blur.bx = bx; blur.by = by; blur.quality = quality;
}

void render_webgpu_set_blur_invert(WebGPURenderContext* ctx, int on) { (void) ctx; (void) on; }
void render_webgpu_set_blur_shift(WebGPURenderContext* ctx, int sx, int sy) { (void) ctx; shift_x = sx; shift_y = sy; }
void render_webgpu_set_cm_keep_empty(WebGPURenderContext* ctx, int on) { (void) ctx; cm_keep_empty = on; }

void render_webgpu_set_cm_bias_rect(WebGPURenderContext* ctx, int x0, int y0, int x1, int y1)
{
	(void) ctx;
	cm_bias.x0 = x0; cm_bias.y0 = y0; cm_bias.x1 = x1; cm_bias.y1 = y1;
}

void render_webgpu_run_color_matrix(WebGPURenderContext* ctx, const float* m20)
{
	flush_blur();
	Target* f = finished();
	const SoftRect bias = cm_bias;
	const int keep = cm_keep_empty;
	cm_bias.x0 = cm_bias.y0 = cm_bias.x1 = cm_bias.y1 = 0;
	cm_keep_empty = 0;
	if (!ctx->renderer_ok || f == NULL || m20 == NULL) return;
	SoftRect r = f->dirty;
	if (!rect_empty(bias))
	{
		const SoftRect b = { bias.x0 + f->ox, bias.y0 + f->oy, bias.x1 + f->ox, bias.y1 + f->oy };
		rect_join(&r, b);
	}
	r = grown(f, r, 0);
	if (rect_empty(r)) return;
	static uint8_t* empty = NULL; static size_t empty_cap = 0;
	const int w = r.x1 - r.x0, h = r.y1 - r.y0;
	if (keep)
	{
		empty = grow(empty, &empty_cap, (size_t) w * h, 1);
		for (int y = 0; y < h; y++)
			for (int x = 0; x < w; x++) empty[(size_t) y * w + x] = f->px[(size_t) (r.y0 + y) * f->w + r.x0 + x] == 0;
	}
	SoftImg v = view(f, r);
	soft_color_matrix(&v, m20);
	if (keep)
		for (int y = 0; y < h; y++)
			for (int x = 0; x < w; x++)
				if (empty[(size_t) y * w + x]) f->px[(size_t) (r.y0 + y) * f->w + r.x0 + x] = 0;
	f->dirty = r;
}

static inline uint32_t rgb_of(float r, float g, float b)
{
	return (uint32_t) (clamp01(r) * 255.0f + 0.5f) << 16 | (uint32_t) (clamp01(g) * 255.0f + 0.5f) << 8
	     | (uint32_t) (clamp01(b) * 255.0f + 0.5f);
}

// Glow / shadow / bevel of the finished layer, onto the current target or back into the layer.
// The blur asked for is still pending, so the layer is the unblurred object; the caller
// does not always snapshot it.
static void compose(WebGPURenderContext* ctx, int to_layer, int kind, float offx, float offy,
                    const float c1[4], const float c2[4], float strength, int variant, int knockout, int source)
{
	const float bx = blur.on ? blur.bx : 1.0f, by = blur.on ? blur.by : 1.0f;
	const int quality = blur.on ? blur.quality : 1;
	const float dx = -offx * W - shift_x, dy = -offy * H - shift_y;
	blur.on = 0;
	shift_x = shift_y = 0;
	Target* f = finished();
	if (!ctx->renderer_ok || f == NULL || rect_empty(f->dirty)) return;
	const float angle = atan2f(dy, dx), dist = hypotf(dx, dy);
	const SoftRect r = grown(f, f->dirty, blur_margin(bx, by, quality) + (dist < 512.0f ? (int) ceilf(dist) : 512) + 1);
	Target* out = f;
	if (!to_layer)
	{
		out = &scratch;
		if (!target_size(out, f->w, f->h)) return;
		target_clear(out);
		out->ox = f->ox; out->oy = f->oy;
	}
	SoftImg dst = view(out, r);
	if (kind == 0)
	{
		const SoftImg src = view(f, r);
		soft_shadow(&dst, &src, bx, by, strength, quality, rgb_of(c1[0], c1[1], c1[2]), c1[3], angle, dist,
		            variant == 1, knockout, !source && !knockout);
	}
	else
	{
		// Bevel, approximated: a highlight on one side and a shade on the other, inside the object.
		static Target object, shade;
		copy_target(&object, f);
		if (!target_size(&shade, f->w, f->h)) return;
		target_clear(&shade);
		const SoftImg src = view(&object, r);
		SoftImg d2 = view(&shade, r);
		const SoftRect all = { 0, 0, dst.w, dst.h };
		for (int y = 0; y < dst.h; y++)
		{
			if (source && !knockout) memcpy(dst.px + (size_t) y * dst.stride, src.px + (size_t) y * src.stride, (size_t) dst.w * 4);
			else memset(dst.px + (size_t) y * dst.stride, 0, (size_t) dst.w * 4);
		}
		soft_shadow(&d2, &src, bx, by, strength, quality, rgb_of(c1[0], c1[1], c1[2]), c1[3], angle + 3.14159265f, dist, 1, 0, 1);
		soft_blend(&dst, &d2, 0, 0, all, 1, 1.0f, NULL, 0);
		soft_shadow(&d2, &src, bx, by, strength, quality, rgb_of(c2[0], c2[1], c2[2]), c2[3], angle, dist, 1, 0, 1);
		soft_blend(&dst, &d2, 0, 0, all, 1, 1.0f, NULL, 0);
		shade.dirty = r;
	}
	out->dirty = r;
	if (!to_layer) lay(ctx, out, 1, 1.0f, 0, 0, NULL);
}

void render_webgpu_compose_filter(WebGPURenderContext* ctx, int kind, float offx, float offy,
                                  float c1r, float c1g, float c1b, float c1a, float c2r, float c2g, float c2b, float c2a,
                                  float strength, int variant, int knockout, int composite_source)
{
	const float c1[4] = { c1r, c1g, c1b, c1a }, c2[4] = { c2r, c2g, c2b, c2a };
	compose(ctx, 0, kind, offx, offy, c1, c2, strength, variant, knockout, composite_source);
}

void render_webgpu_compose_filter_to_layer(WebGPURenderContext* ctx, int kind, float offx, float offy,
                                           float c1r, float c1g, float c1b, float c1a, float c2r, float c2g, float c2b, float c2a,
                                           float strength, int variant, int knockout, int composite_source)
{
	const float c1[4] = { c1r, c1g, c1b, c1a }, c2[4] = { c2r, c2g, c2b, c2a };
	compose(ctx, 1, kind, offx, offy, c1, c2, strength, variant, knockout, composite_source);
}

void render_webgpu_composite_alpha_mask(WebGPURenderContext* ctx, float mask_alpha, float mask_add)
{
	flush_blur();
	Target* f = finished();
	const Target* s = &snap[depth];
	if (!ctx->renderer_ok || f == NULL || s->px == NULL) return;
	for (int y = f->dirty.y0; y < f->dirty.y1; y++)
	{
		uint32_t* row = f->px + (size_t) y * f->w;
		const int sy = y - f->oy + s->oy;
		for (int x = f->dirty.x0; x < f->dirty.x1; x++)
		{
			const int sx = x - f->ox + s->ox;
			const float a = sx >= 0 && sy >= 0 && sx < s->w && sy < s->h
			                ? (float) (s->px[(size_t) sy * s->w + sx] >> 24) / 255.0f : 0.0f;
			const u32 k = (u32) (clamp01(a * mask_alpha + mask_add) * 255.0f + 0.5f);
			const uint32_t c = row[x];
			if (k != 255)
				row[x] = div255((c & 255) * k) | div255((c >> 8 & 255) * k) << 8 | div255((c >> 16 & 255) * k) << 16
				       | div255((c >> 24) * k) << 24;
		}
	}
	lay(ctx, f, 1, 1.0f, 0, 0, NULL);
}

void render_webgpu_run_displacement(WebGPURenderContext* ctx, const uint32_t* map_pixels, u32 map_w, u32 map_h,
                                    float rect_x, float rect_y, float rect_w, float rect_h, float map_point_x,
                                    float map_point_y, float scale_x, float scale_y, float viewscale, int comp_x,
                                    int comp_y, int mode, float cr, float cg, float cb, float ca)
{
	(void) ctx; (void) map_pixels; (void) map_w; (void) map_h; (void) rect_x; (void) rect_y; (void) rect_w; (void) rect_h;
	(void) map_point_x; (void) map_point_y; (void) scale_x; (void) scale_y; (void) viewscale; (void) comp_x; (void) comp_y;
	(void) mode; (void) cr; (void) cg; (void) cb; (void) ca;
	flush_blur();
	MISSING("displacement map filter (drawn without it)");
}

void render_webgpu_set_blend_mode(WebGPURenderContext* ctx, u8 mode)
{
	(void) ctx;
	blend_now = mode == 5 || mode == 6 || mode == 8 || mode == 9 || mode == 11 || mode == 12 ? mode : 0;
}

int render_webgpu_blend_mode_is_layered(WebGPURenderContext* ctx, u8 mode)
{
	return ctx->renderer_ok && mode >= 2 && mode <= 14;
}

void render_webgpu_capture_backdrop(WebGPURenderContext* ctx, u8 mode) { (void) ctx; (void) mode; }

void render_webgpu_composite_blend(WebGPURenderContext* ctx, u8 mode, u32 stencil_ref)
{
	(void) stencil_ref;
	flush_blur();
	Target* f = finished();
	if (ctx->renderer_ok && f != NULL) lay_group(ctx, f, mode);
}

int render_webgpu_begin_child_layer(WebGPURenderContext* ctx, u8 mode)
{
	if (!ctx->renderer_ok || mode > 14 || lost_depth > 0 || depth + 1 >= DEPTH_MAX) return 0;
	filter_pad = 0;
	render_webgpu_begin_offscreen_pass(ctx);
	return lost_depth == 0;
}

void render_webgpu_end_child_layer(WebGPURenderContext* ctx, u8 mode)
{
	render_webgpu_end_offscreen_pass(ctx);
	Target* f = finished();
	if (ctx->renderer_ok && f != NULL) lay(ctx, f, mode, 1.0f, 0, 0, NULL);
}

int render_webgpu_begin_nested_filter(WebGPURenderContext* ctx) { return ctx->renderer_ok; }
void render_webgpu_end_nested_filter(WebGPURenderContext* ctx) { (void) ctx; }

// --- what only the GPU renderer has ----------------------------------------
// Text is drawn straight into the frame (no layer of its own), and the scans for
// BitmapData.draw answer "no": the caller then uses its own triangles.
int render_webgpu_begin_text_layer(WebGPURenderContext* ctx) { (void) ctx; return 0; }
void render_webgpu_end_text_layer(WebGPURenderContext* ctx, float r, float g, float b, float a) { (void) ctx; (void) r; (void) g; (void) b; (void) a; }
int render_webgpu_begin_turned_layer(WebGPURenderContext* ctx, int x0, int y0, u32 w, u32 h, int filters) { (void) ctx; (void) x0; (void) y0; (void) w; (void) h; (void) filters; return 0; }
void render_webgpu_end_turned_layer(WebGPURenderContext* ctx, const float* world16) { (void) ctx; (void) world16; }
int render_webgpu_cab_group(WebGPURenderContext* ctx, int layer) { (void) ctx; (void) layer; return 0; }
void render_webgpu_cab_blended(WebGPURenderContext* ctx) { (void) ctx; }
void render_webgpu_text_paint(WebGPURenderContext* ctx, int on) { (void) ctx; (void) on; }
void render_webgpu_text_clip(const WebGPURenderContext* ctx, double scale, double t, double origin, float* v, float* size) { (void) ctx; (void) scale; (void) t; (void) origin; (void) v; (void) size; }
void render_webgpu_hq_cached(int add) { (void) add; }
void render_webgpu_hq_filtered(void) {}
void render_webgpu_group_ground(int add, int cached) { (void) add; (void) cached; }
int render_webgpu_high_scan(const WebGPURenderContext* ctx) { (void) ctx; return 0; }
int render_webgpu_high_glyphs(const WebGPURenderContext* ctx) { (void) ctx; return 0; }
int render_webgpu_high_scene(const WebGPURenderContext* ctx) { (void) ctx; return 0; }

const float* render_webgpu_stroke_snap(WebGPURenderContext* ctx, const struct StrokeSnapSrc* src, u32 tid, u32* out_n)
{
	(void) ctx; (void) src; (void) tid;
	if (out_n != NULL) *out_n = 0;
	return NULL;
}

int render_webgpu_draw_scan_path(const float (*path)[3], u32 n, int nonzero, double decl_twips, u32 flags, u32 style,
                                 const double w[6], int Wd, int Ht, int high, const int (**rects)[5])
{
	(void) path; (void) n; (void) nonzero; (void) decl_twips; (void) flags; (void) style; (void) w; (void) Wd; (void) Ht; (void) high; (void) rects;
	return -1;
}

int render_webgpu_draw_scan_run(u32 vert, u32* run_n, int* layer, const double w[6], int Wd, int Ht, int high,
                                const int (**rects)[5])
{
	(void) vert; (void) run_n; (void) layer; (void) w; (void) Wd; (void) Ht; (void) high; (void) rects;
	return -1;
}

int render_webgpu_draw_scan_glyphs(const float (*path)[3], u32 n, const double w[6], int Wd, int Ht, int high, int light,
                                   const int (**rects)[5])
{
	(void) path; (void) n; (void) w; (void) Wd; (void) Ht; (void) high; (void) light; (void) rects;
	return -1;
}

void render_webgpu_dyn_room(WebGPURenderContext* ctx, u32* verts_left, u32* colors_left)
{
	(void) ctx;
	if (verts_left != NULL) *verts_left = 1u << 24;
	if (colors_left != NULL) *colors_left = 1u << 20;
}

void render_webgpu_bevel_offset(double angle_rad, double dist_px, float out[2])
{
	const double deg = floor(angle_rad * 180.0 / 3.14159265358979323846 * 100.0 + 0.5) / 100.0;
	const double a = deg * 3.14159265358979323846 / 180.0;
	const double v[2] = { cos(a) * dist_px * 256.0, sin(a) * dist_px * 256.0 };
	for (int i = 0; i < 2; i++)
		out[i] = (float) ((fabs(v[i] - round(v[i])) < 1e-3 ? round(v[i]) : floor(v[i] + 1.4)) / 256.0);
}

FilterSurface render_webgpu_filter_surface_at(double x, double y) { FilterSurface s = { 0 }; (void) x; (void) y; return s; }
FilterSurface render_webgpu_filter_surface_slot(const WebGPURenderContext* ctx, u32 tid) { FilterSurface s = { 0 }; (void) ctx; (void) tid; return s; }
FilterSurface render_webgpu_filter_surface(FilterSurface s) { FilterSurface o = { 0 }; (void) s; return o; }
LowqBox render_webgpu_lowq_box_world(const WebGPURenderContext* ctx, const double b[4]) { LowqBox o = { 0 }; (void) ctx; (void) b; return o; }
LowqBox render_webgpu_lowq_box(LowqBox b) { LowqBox o = { 0 }; (void) b; return o; }
