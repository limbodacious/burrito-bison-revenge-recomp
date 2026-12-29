// See soft_px.h. Every kernel has a plain C form and an AVX2 form that must give the same
// bytes; g_avx2 picks one.
#include "soft_px.h"
#include "../../build/game/runtime/include/flash_color_matrix.h"
#include <immintrin.h>
#include <malloc.h>
#include <math.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#pragma STDC FP_CONTRACT OFF
#define AVX2 __attribute__((target("avx2")))
#define INLINE static inline __attribute__((always_inline))
#define SMALL_JOB 16384        // pixels: below this the caller does it alone

static int g_avx2;
__attribute__((constructor)) static void soft_px_init(void)
{
	__builtin_cpu_init();
	g_avx2 = __builtin_cpu_supports("avx2") != 0;
}

INLINE int imin(int a, int b) { return a < b ? a : b; }
INLINE int imax(int a, int b) { return a > b ? a : b; }
INLINE uint32_t umin(uint32_t a, uint32_t b) { return a < b ? a : b; }
INLINE uint32_t div255r(uint32_t x) { return ((x + 128) * 257) >> 16; }   // nearest, x <= 65025
INLINE uint32_t ch(uint32_t p, int k) { return (p >> (8 * k)) & 255; }
INLINE uint32_t mk(uint32_t r, uint32_t g, uint32_t b, uint32_t a) { return r | g << 8 | b << 16 | a << 24; }

// Grow-only scratch, one set per thread.
static void* scratch(int slot, size_t bytes)
{
	static __thread struct { void* p; size_t n; } s[4];
	if (s[slot].n < bytes)
	{
		_aligned_free(s[slot].p);
		s[slot].n = bytes + bytes / 4;
		s[slot].p = _aligned_malloc(s[slot].n, 32);
		if (s[slot].p == NULL) s[slot].n = 0;
	}
	return s[slot].p;
}

// ---------------------------------------------------------------- threads

#define MAX_WORKERS 3
static struct
{
	SRWLOCK lock, owner;
	CONDITION_VARIABLE go, done;
	void (*fn)(void*, int, int);
	void* arg;
	int y0, y1, step, pieces, busy, workers, started;
	unsigned round;
	volatile LONG next;
} P = { .lock = SRWLOCK_INIT, .owner = SRWLOCK_INIT, .go = CONDITION_VARIABLE_INIT, .done = CONDITION_VARIABLE_INIT };
static __thread int t_inside;

static void pool_work(void (*fn)(void*, int, int), void* arg, int y0, int y1, int step, int pieces)
{
	t_inside = 1;
	for (int i; (i = (int) InterlockedIncrement(&P.next) - 1) < pieces; )
		fn(arg, y0 + i * step, imin(y1, y0 + (i + 1) * step));
	t_inside = 0;
}

static DWORD WINAPI pool_thread(void* unused)
{
	unsigned seen = 0;
	(void) unused;
	AcquireSRWLockExclusive(&P.lock);
	for (;;)
	{
		while (P.round == seen) SleepConditionVariableSRW(&P.go, &P.lock, INFINITE, 0);
		seen = P.round;
		if (P.fn == NULL) continue;   // woke after the job was over
		void (*fn)(void*, int, int) = P.fn;
		void* arg = P.arg;
		const int y0 = P.y0, y1 = P.y1, step = P.step, pieces = P.pieces;
		P.busy++;
		ReleaseSRWLockExclusive(&P.lock);
		pool_work(fn, arg, y0, y1, step, pieces);
		AcquireSRWLockExclusive(&P.lock);
		if (--P.busy == 0) WakeConditionVariable(&P.done);
	}
	return 0;
}

static void pool_run(void (*fn)(void*, int, int), void* arg, int y0, int y1)
{
	if (t_inside || !TryAcquireSRWLockExclusive(&P.owner)) { fn(arg, y0, y1); return; }
	if (!P.started)
	{
		SYSTEM_INFO si;
		GetSystemInfo(&si);
		const int want = imin((int) si.dwNumberOfProcessors - 1, MAX_WORKERS);
		for (int i = 0; i < want; i++)
		{
			HANDLE h = CreateThread(NULL, 0, pool_thread, NULL, 0, NULL);
			if (h != NULL) { CloseHandle(h); P.workers++; }
		}
		P.started = 1;
	}
	if (P.workers == 0) fn(arg, y0, y1);
	else
	{
		const int rows = y1 - y0, wanted = (P.workers + 1) * 4;
		const int step = imax(1, (rows + wanted - 1) / wanted), pieces = (rows + step - 1) / step;
		AcquireSRWLockExclusive(&P.lock);
		P.fn = fn; P.arg = arg; P.y0 = y0; P.y1 = y1; P.step = step; P.pieces = pieces; P.next = 0;
		P.round++;
		ReleaseSRWLockExclusive(&P.lock);
		WakeAllConditionVariable(&P.go);
		pool_work(fn, arg, y0, y1, step, pieces);
		AcquireSRWLockExclusive(&P.lock);
		P.fn = NULL;
		while (P.busy > 0) SleepConditionVariableSRW(&P.done, &P.lock, INFINITE, 0);
		ReleaseSRWLockExclusive(&P.lock);
	}
	ReleaseSRWLockExclusive(&P.owner);
}

void soft_parallel(void (*fn)(void* arg, int y0, int y1), void* arg, int y0, int y1)
{
	if (y1 <= y0) return;
	if (y1 - y0 < 16) fn(arg, y0, y1);
	else pool_run(fn, arg, y0, y1);
}

// Internal jobs are judged by pixels, so a few costly items (blur column strips) split too.
static void split(void (*fn)(void*, int, int), void* arg, int y0, int y1, int64_t pixels)
{
	if (y1 <= y0) return;
	if (pixels < SMALL_JOB || y1 - y0 < 2) fn(arg, y0, y1);
	else pool_run(fn, arg, y0, y1);
}

// ---------------------------------------------------------------- AVX2 helpers

#define ADD(a, b) _mm256_add_epi32(a, b)
#define SUB(a, b) _mm256_sub_epi32(a, b)
#define MUL(a, b) _mm256_mullo_epi32(a, b)
#define DIV255F(x) _mm256_srli_epi32(MUL(x, _mm256_set1_epi32(0x8081)), 23)   // floor, 0 <= x <= 65535

// round(a * b / 255) on 32 bytes.
INLINE AVX2 __m256i mul255_8(__m256i a, __m256i b)
{
	const __m256i z = _mm256_setzero_si256(), h = _mm256_set1_epi16(128), m = _mm256_set1_epi16(257);
	__m256i lo = _mm256_mullo_epi16(_mm256_unpacklo_epi8(a, z), _mm256_unpacklo_epi8(b, z));
	__m256i hi = _mm256_mullo_epi16(_mm256_unpackhi_epi8(a, z), _mm256_unpackhi_epi8(b, z));
	lo = _mm256_mulhi_epu16(_mm256_add_epi16(lo, h), m);
	hi = _mm256_mulhi_epu16(_mm256_add_epi16(hi, h), m);
	return _mm256_packus_epi16(lo, hi);
}
// Each pixel's alpha in all four of its bytes.
INLINE AVX2 __m256i alpha4(__m256i p)
{
	const __m256i s = _mm256_setr_epi8(3, 3, 3, 3, 7, 7, 7, 7, 11, 11, 11, 11, 15, 15, 15, 15,
	                                   3, 3, 3, 3, 7, 7, 7, 7, 11, 11, 11, 11, 15, 15, 15, 15);
	return _mm256_shuffle_epi8(p, s);
}
// 8 coverage bytes, each in all four bytes of its pixel.
INLINE AVX2 __m256i cov4(const uint8_t* c)
{
	const __m256i v = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i*) c));
	return _mm256_mullo_epi32(v, _mm256_set1_epi32(0x01010101));
}
INLINE AVX2 __m256i over8(__m256i d, __m256i s)
{
	const __m256i inv = _mm256_xor_si256(alpha4(s), _mm256_set1_epi8(-1));
	return _mm256_adds_epu8(s, mul255_8(d, inv));
}
INLINE AVX2 void store8_bytes(uint8_t* out, __m256i v)   // 8 int32 in 0..255 to 8 bytes
{
	const __m128i w = _mm_packus_epi32(_mm256_castsi256_si128(v), _mm256_extracti128_si256(v, 1));
	_mm_storel_epi64((__m128i*) out, _mm_packus_epi16(w, w));
}
INLINE AVX2 __m256i load8_bytes(const uint8_t* p)
{
	return _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i*) p));
}

// ---------------------------------------------------------------- spans

INLINE uint32_t scale_px(uint32_t p, uint32_t m)
{
	return mk(div255r(ch(p, 0) * m), div255r(ch(p, 1) * m), div255r(ch(p, 2) * m), div255r(ch(p, 3) * m));
}
INLINE uint32_t over_px(uint32_t d, uint32_t s)
{
	const uint32_t k = 255 - (s >> 24);
	uint32_t r = 0;
	for (int i = 0; i < 4; i++) r |= umin(255, ch(s, i) + div255r(ch(d, i) * k)) << (8 * i);
	return r;
}

static AVX2 int span_solid_avx2(uint32_t* dst, const uint8_t* cov, int n, uint32_t c)
{
	const __m256i col = _mm256_set1_epi32((int) c);
	int i = 0;
	if (cov == NULL && (c >> 24) == 255)
		for (; i + 8 <= n; i += 8) _mm256_storeu_si256((__m256i*) (dst + i), col);
	else if (cov == NULL)
		for (; i + 8 <= n; i += 8)
			_mm256_storeu_si256((__m256i*) (dst + i), over8(_mm256_loadu_si256((const __m256i*) (dst + i)), col));
	else
		for (; i + 8 <= n; i += 8)
		{
			uint64_t q;
			memcpy(&q, cov + i, 8);
			if (q == 0) continue;
			if (q == ~0ull && (c >> 24) == 255) { _mm256_storeu_si256((__m256i*) (dst + i), col); continue; }
			const __m256i s = mul255_8(col, cov4(cov + i));
			_mm256_storeu_si256((__m256i*) (dst + i), over8(_mm256_loadu_si256((const __m256i*) (dst + i)), s));
		}
	return i;
}

void soft_span_solid(uint32_t* dst, const uint8_t* cov, int n, uint32_t premul_rgba)
{
	int i = g_avx2 ? span_solid_avx2(dst, cov, n, premul_rgba) : 0;
	for (; i < n; i++)
		dst[i] = over_px(dst[i], cov ? scale_px(premul_rgba, cov[i]) : premul_rgba);
}

static AVX2 int span_src_avx2(uint32_t* dst, const uint32_t* src, const uint8_t* cov, int n)
{
	const __m256i amask = _mm256_set1_epi32((int) 0xFF000000u);
	int i = 0;
	for (; i + 8 <= n; i += 8)
	{
		uint64_t q = ~0ull;
		if (cov) memcpy(&q, cov + i, 8);
		if (q == 0) continue;
		__m256i s = _mm256_loadu_si256((const __m256i*) (src + i));
		if (_mm256_testz_si256(s, s)) continue;
		if (q != ~0ull) s = mul255_8(s, cov4(cov + i));
		else if (_mm256_testc_si256(s, amask)) { _mm256_storeu_si256((__m256i*) (dst + i), s); continue; }
		_mm256_storeu_si256((__m256i*) (dst + i), over8(_mm256_loadu_si256((const __m256i*) (dst + i)), s));
	}
	return i;
}

void soft_span_src(uint32_t* dst, const uint32_t* src, const uint8_t* cov, int n)
{
	int i = g_avx2 ? span_src_avx2(dst, src, cov, n) : 0;
	for (; i < n; i++)
		dst[i] = over_px(dst[i], cov ? scale_px(src[i], cov[i]) : src[i]);
}

// ---------------------------------------------------------------- colour transform

static uint32_t cx_px(uint32_t p, const SoftCx* cx)
{
	if ((p >> 24) == 0) return p;
	const float a = (float) (p >> 24);
	float o[4];
	for (int k = 0; k < 4; k++)
	{
		const float v = (float) ch(p, k) / (k == 3 ? 255.0f : a);
		const float hi = v > 1.0f ? v : 1.0f;
		float r = v * cx->mul[k] + cx->add[k];
		r = r > 0.0f ? r : 0.0f;
		o[k] = r < hi ? r : hi;
	}
	uint32_t out = 0;
	for (int k = 0; k < 4; k++)
	{
		float r = o[k] * (k == 3 ? 1.0f : o[3]) * 255.0f + 0.5f;
		r = r < 255.0f ? r : 255.0f;
		out |= (uint32_t) (int) r << (8 * k);
	}
	return out;
}

static AVX2 int cx_avx2(uint32_t* px, int n, const SoftCx* cx)
{
	const __m256 mul = _mm256_broadcast_ps((const __m128*) cx->mul), add = _mm256_broadcast_ps((const __m128*) cx->add);
	const __m256 k255 = _mm256_set1_ps(255.0f), one = _mm256_set1_ps(1.0f), half = _mm256_set1_ps(0.5f), z = _mm256_setzero_ps();
	int i = 0;
	for (; i + 2 <= n; i += 2)
	{
		const __m128i in = _mm_loadl_epi64((const __m128i*) (px + i));
		if (_mm_testz_si128(in, _mm_set1_epi32((int) 0xFF000000u))) continue;
		const __m256i ints = _mm256_cvtepu8_epi32(in);
		const __m256 c = _mm256_cvtepi32_ps(ints);
		const __m256 a = _mm256_permute_ps(c, 0xFF);
		const __m256 v = _mm256_div_ps(c, _mm256_blend_ps(a, k255, 0x88));
		__m256 o = _mm256_add_ps(_mm256_mul_ps(v, mul), add);
		o = _mm256_min_ps(_mm256_max_ps(o, z), _mm256_max_ps(v, one));
		const __m256 oa = _mm256_blend_ps(_mm256_permute_ps(o, 0xFF), one, 0x88);
		__m256 r = _mm256_add_ps(_mm256_mul_ps(_mm256_mul_ps(o, oa), k255), half);
		r = _mm256_min_ps(r, k255);
		// a clear pixel stays as it was
		const __m256i clear = _mm256_castps_si256(_mm256_cmp_ps(a, z, _CMP_EQ_OQ));
		store8_bytes((uint8_t*) (px + i), _mm256_blendv_epi8(_mm256_cvttps_epi32(r), ints, clear));
	}
	return i;
}

void soft_cx_span(uint32_t* px, int n, const SoftCx* cx)
{
	int i = 0;
	for (; i < 4; i++) if (cx->mul[i] != 1.0f || cx->add[i] != 0.0f) break;
	if (i == 4) return;
	i = g_avx2 ? cx_avx2(px, n, cx) : 0;
	for (; i < n; i++) px[i] = cx_px(px[i], cx);
}

// ---------------------------------------------------------------- blend modes

enum { K_OVER, K_SCREEN, K_ADD, K_SUBTRACT, K_ALPHA, K_ERASE,
       K_MULTIPLY, K_LIGHTEN, K_DARKEN, K_DIFFERENCE, K_INVERT, K_OVERLAY, K_HARDLIGHT };

static uint32_t blend_px(int k, uint32_t d, uint32_t s)
{
	const int sa = (int) (s >> 24), da = (int) (d >> 24);
	uint32_t r = 0;
	switch (k)
	{
	case K_OVER: return over_px(d, s);
	case K_SCREEN:
		for (int i = 0; i < 4; i++) r |= umin(255, ch(s, i) + div255r(ch(d, i) * (255 - ch(s, i)))) << (8 * i);
		return r;
	case K_ADD:
		for (int i = 0; i < 4; i++) r |= umin(255, ch(s, i) + ch(d, i)) << (8 * i);
		return r;
	case K_SUBTRACT:
		for (int i = 0; i < 3; i++) r |= (uint32_t) imax(0, (int) ch(d, i) - (int) ch(s, i)) << (8 * i);
		return r | (uint32_t) imin(255, sa + da) << 24;
	case K_ALPHA: return sa == 0 ? d : scale_px(d, (uint32_t) sa);
	case K_ERASE: return sa == 0 ? d : scale_px(d, (uint32_t) (255 - sa));
	}
	if (sa == 0) return d;
	for (int i = 0; i < 3; i++)
	{
		const int a = (int) ch(s, i), b = (int) ch(d, i);
		int t = 0;
		switch (k)
		{
		case K_MULTIPLY: t = a * b; break;
		case K_LIGHTEN: t = imax(a * da, b * sa); break;
		case K_DARKEN: t = imin(a * da, b * sa); break;
		case K_DIFFERENCE: t = abs(a * da - b * sa); break;
		case K_INVERT: t = da == 0 ? 0 : (da - b) * sa + (sa - a) * (255 - da); break;
		case K_OVERLAY: t = 2 * b <= da ? 2 * a * b : sa * da - 2 * (da - b) * (sa - a) - 1; break;
		default: t = da == 0 ? 0 : 2 * a <= sa ? 2 * a * b : sa * da - 2 * (da - b) * (sa - a) - 1; break;
		}
		const int v = a * (255 - da) + b * (255 - sa) + t;
		r |= (uint32_t) (imin(imax(v, 0), 65025) / 255) << (8 * i);
	}
	return r | (uint32_t) imin(255, sa + da * (255 - sa) / 255) << 24;
}

INLINE AVX2 __m256i complex8(const int k, __m256i d, __m256i s)
{
	const __m256i c255 = _mm256_set1_epi32(255), z = _mm256_setzero_si256(), top = _mm256_set1_epi32(65025);
	const __m256i sa = _mm256_srli_epi32(s, 24), da = _mm256_srli_epi32(d, 24);
	const __m256i nsa = SUB(c255, sa), nda = SUB(c255, da);
	const __m256i da0 = _mm256_cmpeq_epi32(da, z);
	__m256i r = _mm256_slli_epi32(_mm256_min_epi32(c255, ADD(sa, DIV255F(MUL(da, nsa)))), 24);
	for (int i = 0; i < 3; i++)
	{
		const __m256i a = _mm256_and_si256(_mm256_srli_epi32(s, 8 * i), c255);
		const __m256i b = _mm256_and_si256(_mm256_srli_epi32(d, 8 * i), c255);
		__m256i t;
		if (k == K_MULTIPLY) t = MUL(a, b);
		else if (k == K_LIGHTEN) t = _mm256_max_epi32(MUL(a, da), MUL(b, sa));
		else if (k == K_DARKEN) t = _mm256_min_epi32(MUL(a, da), MUL(b, sa));
		else if (k == K_DIFFERENCE) t = _mm256_abs_epi32(SUB(MUL(a, da), MUL(b, sa)));
		else if (k == K_INVERT) t = _mm256_andnot_si256(da0, ADD(MUL(SUB(da, b), sa), MUL(SUB(sa, a), nda)));
		else
		{
			const __m256i twice = _mm256_slli_epi32(MUL(a, b), 1);
			const __m256i other = SUB(SUB(MUL(sa, da), _mm256_slli_epi32(MUL(SUB(da, b), SUB(sa, a)), 1)), _mm256_set1_epi32(1));
			const __m256i high = k == K_OVERLAY ? _mm256_cmpgt_epi32(_mm256_slli_epi32(b, 1), da)
			                                    : _mm256_cmpgt_epi32(_mm256_slli_epi32(a, 1), sa);
			t = _mm256_blendv_epi8(twice, other, high);
			if (k == K_HARDLIGHT) t = _mm256_andnot_si256(da0, t);
		}
		__m256i v = ADD(ADD(MUL(a, nda), MUL(b, nsa)), t);
		v = _mm256_min_epi32(_mm256_max_epi32(v, z), top);
		r = _mm256_or_si256(r, _mm256_slli_epi32(DIV255F(v), 8 * i));
	}
	return _mm256_blendv_epi8(r, d, _mm256_cmpeq_epi32(sa, z));
}

INLINE AVX2 __m256i blend8(const int k, __m256i d, __m256i s)
{
	const __m256i ones = _mm256_set1_epi8(-1), amask = _mm256_set1_epi32((int) 0xFF000000u), z = _mm256_setzero_si256();
	switch (k)
	{
	case K_OVER: return over8(d, s);
	case K_SCREEN: return _mm256_adds_epu8(s, mul255_8(d, _mm256_xor_si256(s, ones)));
	case K_ADD: return _mm256_adds_epu8(s, d);
	case K_SUBTRACT: return _mm256_blendv_epi8(_mm256_subs_epu8(d, s), _mm256_adds_epu8(d, s), amask);
	case K_ALPHA:
		return _mm256_blendv_epi8(mul255_8(d, alpha4(s)), d, _mm256_cmpeq_epi32(_mm256_and_si256(s, amask), z));
	case K_ERASE:
		return _mm256_blendv_epi8(mul255_8(d, _mm256_xor_si256(alpha4(s), ones)), d,
		                          _mm256_cmpeq_epi32(_mm256_and_si256(s, amask), z));
	}
	return complex8(k, d, s);
}

INLINE AVX2 int blend_loop(const int k, uint32_t* d, const uint32_t* s, int n)
{
	int i = 0;
	for (; i + 8 <= n; i += 8)
	{
		const __m256i sv = _mm256_loadu_si256((const __m256i*) (s + i));
		if (_mm256_testz_si256(sv, sv)) continue;   // every mode leaves dst under nothing
		const __m256i dv = _mm256_loadu_si256((const __m256i*) (d + i));
		_mm256_storeu_si256((__m256i*) (d + i), blend8(k, dv, sv));
	}
	return i;
}

static AVX2 int blend_avx2(int k, uint32_t* d, const uint32_t* s, int n)
{
#define ONE(K) case K: return blend_loop(K, d, s, n)
	switch (k)
	{
		ONE(K_OVER); ONE(K_SCREEN); ONE(K_ADD); ONE(K_SUBTRACT); ONE(K_ALPHA); ONE(K_ERASE);
		ONE(K_MULTIPLY); ONE(K_LIGHTEN); ONE(K_DARKEN); ONE(K_DIFFERENCE); ONE(K_INVERT);
		ONE(K_OVERLAY); ONE(K_HARDLIGHT);
	}
#undef ONE
	return 0;
}

static void blend_row(int k, uint32_t* d, const uint32_t* s, int n)
{
	int i = g_avx2 ? blend_avx2(k, d, s, n) : 0;
	for (; i < n; i++) d[i] = blend_px(k, d[i], s[i]);
}

typedef struct
{
	SoftImg* dst; const SoftImg* src;
	int dx, dy, x0, x1, kind, cut_first, scaled;   // cut_first: the mode takes source * mask
	const uint8_t* mask; int mask_stride, mx, my;
	uint32_t ia; uint8_t lut[256];
} BlendJob;

#define CHUNK 256

static void blend_rows(void* arg, int y0, int y1)
{
	const BlendJob* j = (const BlendJob*) arg;
	uint32_t sbuf[CHUNK], keep[CHUNK];
	for (int y = y0; y < y1; y++)
	{
		uint32_t* d = j->dst->px + (size_t) y * j->dst->stride;
		const uint32_t* s = j->src->px + (size_t) (y - j->dy) * j->src->stride;
		const uint8_t* m = j->mask ? j->mask + (ptrdiff_t) (y - j->my) * j->mask_stride : NULL;
		if (!j->scaled && !m) { blend_row(j->kind, d + j->x0, s + (j->x0 - j->dx), j->x1 - j->x0); continue; }
		for (int x = j->x0; x < j->x1; x += CHUNK)
		{
			const int n = imin(CHUNK, j->x1 - x);
			const uint32_t* row = s + (x - j->dx);
			if (j->scaled)
			{
				for (int i = 0; i < n; i++)
				{
					const uint32_t p = row[i];
					if (j->cut_first)
						sbuf[i] = mk((ch(p, 0) * j->ia) >> 8, (ch(p, 1) * j->ia) >> 8, (ch(p, 2) * j->ia) >> 8, (ch(p, 3) * j->ia) >> 8);
					else
						sbuf[i] = mk(j->lut[ch(p, 0)], j->lut[ch(p, 1)], j->lut[ch(p, 2)], j->lut[ch(p, 3)]);
				}
				row = sbuf;
			}
			if (m && j->cut_first)
			{
				const uint8_t* c = m + (x - j->mx);
				for (int i = 0; i < n; i++) sbuf[i] = scale_px(row[i], c[i]);
				row = sbuf;
			}
			if (m && !j->cut_first) memcpy(keep, d + x, (size_t) n * 4);
			blend_row(j->kind, d + x, row, n);
			if (m && !j->cut_first)
			{
				const uint8_t* c = m + (x - j->mx);
				for (int i = 0; i < n; i++)
				{
					const uint32_t a = keep[i], b = d[x + i], w = c[i];
					if (w == 255 || a == b) continue;
					uint32_t r = 0;
					for (int k = 0; k < 4; k++) r |= div255r(ch(a, k) * (255 - w) + ch(b, k) * w) << (8 * k);
					d[x + i] = r;
				}
			}
		}
	}
}

void soft_blend(SoftImg* dst, const SoftImg* src, int dx, int dy, SoftRect clip, int flash_mode,
                float alpha, const uint8_t* mask, int mask_stride)
{
	static const int kinds[15] = { K_OVER, K_OVER, K_OVER, K_MULTIPLY, K_SCREEN, K_LIGHTEN, K_DARKEN,
		K_DIFFERENCE, K_ADD, K_SUBTRACT, K_INVERT, K_ALPHA, K_ERASE, K_OVERLAY, K_HARDLIGHT };
	const int x0 = imax(imax(clip.x0, 0), dx), x1 = imin(imin(clip.x1, dst->w), dx + src->w);
	const int y0 = imax(imax(clip.y0, 0), dy), y1 = imin(imin(clip.y1, dst->h), dy + src->h);
	if (x1 <= x0 || y1 <= y0) return;
	BlendJob j;
	j.dst = dst; j.src = src; j.dx = dx; j.dy = dy; j.x0 = x0; j.x1 = x1;
	j.kind = flash_mode >= 0 && flash_mode < 15 ? kinds[flash_mode] : K_OVER;
	j.cut_first = j.kind == K_OVER || j.kind == K_SCREEN || j.kind == K_ADD || j.kind == K_SUBTRACT;
	j.mask = mask; j.mask_stride = mask_stride; j.mx = clip.x0; j.my = clip.y0;
	j.scaled = alpha < 1.0f;
	if (j.scaled)
	{
		const float a = alpha > 0.0f ? alpha : 0.0f;
		j.ia = (uint32_t) floorf(a * 256.0f + 0.01f);
		for (int i = 0; i < 256; i++) j.lut[i] = (uint8_t) floorf((float) i * a + 0.004f);
	}
	split(blend_rows, &j, y0, y1, (int64_t) (x1 - x0) * (y1 - y0));
}

// ---------------------------------------------------------------- box blur

// One axis: taps -m .. m weigh 64, the two at +-(m + 1) weigh f, all over d = size * 64.
// out = (sum * 64 + f * ends + d / 2000) / d; d / 2000 is the shader's "+ 0.0005".
typedef struct { int m, f, d, bias; uint64_t inv; } Kernel;

static int kernel_make(float size, Kernel* k)
{
	if (size > 255.0f) size = 255.0f;
	if (!(size > 1.0f)) return 0;
	int e;
	frexpf(size, &e);
	const float step = ldexpf(1.0f, e - 6);
	size = floorf(size / step) * step;
	if (!(size > 1.0f)) return 0;
	const float radius = (size - 1.0f) * 0.5f;
	k->m = (int) ceilf(radius) - 1;
	k->f = (int) ((radius - (float) k->m) * 64.0f);
	k->d = (int) (size * 64.0f);
	k->bias = k->d / 2000;
	k->inv = (1ull << 40) / (uint32_t) k->d + 1;   // exact while n * d < 2^40
	return 1;
}
INLINE uint32_t kdiv(const Kernel* k, int sum, int ends)
{
	return (uint32_t) (((uint64_t) (uint32_t) (sum * 64 + k->f * ends + k->bias) * k->inv) >> 40);
}

// One line of n pixels of c channels (1 or 4) into out; the ends repeat.
static void blur_line(const uint8_t* in, uint8_t* out, int n, int c, const Kernel* k)
{
	const int m = k->m, last = n - 1;
	for (int q = 0; q < c; q++)
	{
		const uint8_t* p = in + q;
		int sum = 0;
		for (int t = -m; t <= m; t++) sum += p[imin(imax(t, 0), last) * c];
		for (int i = 0; i < n; i++)
		{
			const int lo = p[imax(i - m - 1, 0) * c], hi = p[imin(i + m + 1, last) * c];
			out[i * c + q] = (uint8_t) kdiv(k, sum, lo + hi);
			sum += hi - p[imax(i - m, 0) * c];
		}
	}
}

INLINE AVX2 __m256i two_px(const uint32_t* a, const uint32_t* b, int i)
{
	return _mm256_cvtepu8_epi32(_mm_unpacklo_epi32(_mm_cvtsi32_si128((int) a[i]), _mm_cvtsi32_si128((int) b[i])));
}
// floor((sum * 64 + f * ends + bias) / d). The numerator is below 2^24 and a quotient that is
// not whole is at least 1/d below the next, far above the float error.
INLINE AVX2 __m256i kdiv8(const Kernel* k, __m256i sum, __m256i ends)
{
	const __m256i n = ADD(ADD(_mm256_slli_epi32(sum, 6), MUL(_mm256_set1_epi32(k->f), ends)), _mm256_set1_epi32(k->bias));
	return _mm256_cvttps_epi32(_mm256_div_ps(_mm256_cvtepi32_ps(n), _mm256_set1_ps((float) k->d)));
}

// Two RGBA lines at once.
static AVX2 void blur_line2(const uint32_t* a, const uint32_t* b, uint32_t* oa, uint32_t* ob, int n, const Kernel* k)
{
	const int m = k->m, last = n - 1;
	__m256i sum = _mm256_setzero_si256();
	for (int t = -m; t <= m; t++) sum = ADD(sum, two_px(a, b, imin(imax(t, 0), last)));
	for (int i = 0; i < n; i++)
	{
		const __m256i lo = two_px(a, b, imax(i - m - 1, 0)), hi = two_px(a, b, imin(i + m + 1, last));
		__m256i v = kdiv8(k, sum, ADD(lo, hi));
		v = _mm256_packus_epi32(v, v);
		v = _mm256_packus_epi16(v, v);
		oa[i] = (uint32_t) _mm256_cvtsi256_si32(v);
		ob[i] = (uint32_t) _mm256_extract_epi32(v, 4);
		sum = ADD(sum, SUB(hi, two_px(a, b, imax(i - m, 0))));
	}
}

typedef struct
{
	uint8_t* base; ptrdiff_t stride;      // of the box being blurred, stride in bytes
	int w, h, c, passes;
	Kernel k;
	const uint8_t* in; uint8_t* out; ptrdiff_t in_stride, out_stride;   // vertical pass
} BlurJob;

#define STRIP 512   // bytes of one column strip of the vertical pass

// All horizontal passes, row by row (two rows at a time when AVX2 and RGBA).
static void blur_h_rows(void* arg, int y0, int y1)
{
	const BlurJob* j = (const BlurJob*) arg;
	const size_t len = (size_t) j->w * j->c;
	uint8_t* tmp = (uint8_t*) scratch(2, len * 4 + 64);
	if (tmp == NULL) return;
	int y = y0;
	while (y < y1)
	{
		const int two = g_avx2 && j->c == 4 && y + 1 < y1;
		uint8_t* row[2] = { j->base + y * j->stride, two ? j->base + (y + 1) * j->stride : NULL };
		uint8_t* cur[2] = { row[0], row[1] };
		for (int p = 0; p < j->passes; p++)
		{
			// the passes go back and forth between two buffers of tmp
			uint8_t* nxt[2] = { tmp + len * (2 * (p & 1)), tmp + len * (2 * (p & 1) + 1) };
			if (two) blur_line2((const uint32_t*) cur[0], (const uint32_t*) cur[1], (uint32_t*) nxt[0], (uint32_t*) nxt[1], j->w, &j->k);
			else blur_line(cur[0], nxt[0], j->w, j->c, &j->k);
			cur[0] = nxt[0];
			cur[1] = nxt[1];
		}
		for (int i = 0; i < 1 + two; i++) memcpy(row[i], cur[i], len);
		y += 1 + two;
	}
}

static AVX2 int blur_v_avx2(const BlurJob* j, int b0, int b1, int* sum)
{
	const Kernel* k = &j->k;
	const int m = k->m, last = j->h - 1, n = (b1 - b0) & ~7;
	const uint8_t* in = j->in + b0;
	for (int t = -m; t <= m; t++)
	{
		const uint8_t* r = in + (ptrdiff_t) imin(imax(t, 0), last) * j->in_stride;
		for (int x = 0; x < n; x += 8)
			_mm256_storeu_si256((__m256i*) (sum + x), ADD(_mm256_loadu_si256((const __m256i*) (sum + x)), load8_bytes(r + x)));
	}
	for (int y = 0; y < j->h; y++)
	{
		const uint8_t* lo = in + (ptrdiff_t) imax(y - m - 1, 0) * j->in_stride;
		const uint8_t* hi = in + (ptrdiff_t) imin(y + m + 1, last) * j->in_stride;
		const uint8_t* drop = in + (ptrdiff_t) imax(y - m, 0) * j->in_stride;
		uint8_t* out = j->out + (ptrdiff_t) y * j->out_stride + b0;
		for (int x = 0; x < n; x += 8)
		{
			const __m256i s = _mm256_loadu_si256((const __m256i*) (sum + x)), l = load8_bytes(lo + x), h = load8_bytes(hi + x);
			const __m256i d = load8_bytes(drop + x);
			store8_bytes(out + x, kdiv8(k, s, ADD(l, h)));
			_mm256_storeu_si256((__m256i*) (sum + x), ADD(s, SUB(h, d)));
		}
	}
	return n;
}

// One vertical pass over column strips s0 .. s1; every byte column is on its own.
static void blur_v_strips(void* arg, int s0, int s1)
{
	const BlurJob* j = (const BlurJob*) arg;
	const Kernel* k = &j->k;
	const int m = k->m, last = j->h - 1, bytes = j->w * j->c;
	int sum[STRIP];
	for (int s = s0; s < s1; s++)
	{
		const int b0 = s * STRIP, b1 = imin(bytes, b0 + STRIP);
		memset(sum, 0, sizeof(sum));
		const int done = g_avx2 ? blur_v_avx2(j, b0, b1, sum) : 0;
		const int first = b0 + done, n = b1 - first;
		if (n <= 0) continue;
		int* sm = sum + done;
		const uint8_t* in = j->in + first;
		for (int t = -m; t <= m; t++)
		{
			const uint8_t* r = in + (ptrdiff_t) imin(imax(t, 0), last) * j->in_stride;
			for (int x = 0; x < n; x++) sm[x] += r[x];
		}
		for (int y = 0; y < j->h; y++)
		{
			const uint8_t* lo = in + (ptrdiff_t) imax(y - m - 1, 0) * j->in_stride;
			const uint8_t* hi = in + (ptrdiff_t) imin(y + m + 1, last) * j->in_stride;
			const uint8_t* drop = in + (ptrdiff_t) imax(y - m, 0) * j->in_stride;
			uint8_t* out = j->out + (ptrdiff_t) y * j->out_stride + first;
			for (int x = 0; x < n; x++)
			{
				const int leaving = drop[x];
				out[x] = (uint8_t) kdiv(k, sm[x], lo[x] + hi[x]);
				sm[x] += hi[x] - leaving;
			}
		}
	}
}

// Blur a box of w * h pixels of c bytes in place. The rows outside ry0 .. ry1 are flat, so
// the horizontal passes would not change them.
static void blur_box(uint8_t* base, ptrdiff_t stride, int w, int h, int c, int ry0, int ry1,
                     int has_x, const Kernel* kx, int has_y, const Kernel* ky, int q)
{
	BlurJob j = { .base = base, .stride = stride, .w = w, .h = h, .c = c, .passes = q };
	if (has_x)
	{
		j.k = *kx;
		split(blur_h_rows, &j, ry0, ry1, (int64_t) w * (ry1 - ry0) * q);
	}
	if (!has_y) return;
	const ptrdiff_t len = (ptrdiff_t) w * c;
	uint8_t* other = (uint8_t*) scratch(1, (size_t) len * h);
	if (other == NULL) return;
	j.k = *ky;
	uint8_t* cur = base;
	ptrdiff_t cur_stride = stride;
	for (int p = 0; p < q; p++)
	{
		j.in = cur; j.in_stride = cur_stride;
		j.out = cur == base ? other : base; j.out_stride = cur == base ? len : stride;
		split(blur_v_strips, &j, 0, (int) ((len + STRIP - 1) / STRIP), (int64_t) w * h);
		cur = j.out; cur_stride = j.out_stride;
	}
	if (cur != base)
		for (int y = 0; y < h; y++) memcpy(base + y * stride, other + y * len, (size_t) len);
}

// The box of the pixels that have a bit of mask set (any byte for a blur, the alpha for a glow).
static int painted_box(const SoftImg* img, uint32_t mask, SoftRect* r)
{
	int x0 = img->w, x1 = 0, y0 = img->h, y1 = 0;
	for (int y = 0; y < img->h; y++)
	{
		const uint32_t* p = img->px + (size_t) y * img->stride;
		int a = 0, b = img->w;
		while (a < b && !(p[a] & mask)) a++;
		if (a == b) continue;
		while (!(p[b - 1] & mask)) b--;
		x0 = imin(x0, a); x1 = imax(x1, b);
		y0 = imin(y0, y); y1 = y + 1;
	}
	r->x0 = x0; r->y0 = y0; r->x1 = x1; r->y1 = y1;
	return y1 > 0;
}

void soft_blur(SoftImg* img, float bx, float by, int quality)
{
	Kernel kx, ky;
	const int q = imin(quality, 15);
	const int has_x = q > 0 && kernel_make(bx, &kx), has_y = q > 0 && kernel_make(by, &ky);
	SoftRect r;
	if (!(has_x || has_y) || !painted_box(img, 0xFFFFFFFFu, &r)) return;
	// each pass spreads the paint by m + 1 at most, so outside this box all stays empty
	const int gx = has_x ? q * (kx.m + 1) : 0, gy = has_y ? q * (ky.m + 1) : 0;
	const int x0 = imax(r.x0 - gx, 0), x1 = imin(r.x1 + gx, img->w);
	const int y0 = imax(r.y0 - gy, 0), y1 = imin(r.y1 + gy, img->h);
	blur_box((uint8_t*) (img->px + (size_t) y0 * img->stride + x0), (ptrdiff_t) img->stride * 4,
	         x1 - x0, y1 - y0, 4, r.y0 - y0, r.y1 - y0, has_x, &kx, has_y, &ky, q);
}

// ---------------------------------------------------------------- glow and drop shadow

typedef struct
{
	SoftImg* dst; const SoftImg* src;
	const uint8_t* plane;            // blurred alpha of the box at bx0, by0 (bw * bh)
	int bx0, by0, bw, bh;
	int ix, iy, fx, fy;              // sample offset: whole pixels and 1/256ths
	int inner, knockout, hide, outside;
	uint32_t effect[256];            // premultiplied filter colour for each blurred level
} GlowJob;

// The blurred alpha at image pixel (x, y): `outside` past the image and around the box.
INLINE int plane_at(const GlowJob* j, int x, int y)
{
	if (x < 0 || y < 0 || x >= j->src->w || y >= j->src->h) return j->outside;
	x -= j->bx0; y -= j->by0;
	if (x < 0 || y < 0 || x >= j->bw || y >= j->bh) return j->outside;
	return j->plane[(size_t) y * j->bw + x];
}
INLINE int level_at(const GlowJob* j, int x, int y)
{
	const int qx = x + j->ix, qy = y + j->iy;
	if (!(j->fx | j->fy)) return plane_at(j, qx, qy);
	const int a = plane_at(j, qx, qy), b = plane_at(j, qx + 1, qy);
	const int c = plane_at(j, qx, qy + 1), d = plane_at(j, qx + 1, qy + 1);
	return ((a * (256 - j->fx) + b * j->fx) * (256 - j->fy) + (c * (256 - j->fx) + d * j->fx) * j->fy) >> 16;
}

// Levels x0 .. x1 (a multiple of 8) of one output row, where all four samples lie in the box.
static AVX2 void level_mid_avx2(const GlowJob* j, int y, int x0, int x1, uint8_t* out)
{
	const uint8_t* r0 = j->plane + (ptrdiff_t) (y + j->iy - j->by0) * j->bw;
	const uint8_t* r1 = r0 + j->bw;
	const int shift = j->ix - j->bx0;
	const __m256i fx = _mm256_set1_epi32(j->fx), nx = _mm256_set1_epi32(256 - j->fx);
	const __m256i fy = _mm256_set1_epi32(j->fy), ny = _mm256_set1_epi32(256 - j->fy);
	for (int x = x0; x < x1; x += 8)
	{
		const int q = x + shift;
		const __m256i top = ADD(MUL(load8_bytes(r0 + q), nx), MUL(load8_bytes(r0 + q + 1), fx));
		const __m256i bot = ADD(MUL(load8_bytes(r1 + q), nx), MUL(load8_bytes(r1 + q + 1), fx));
		store8_bytes(out + x, _mm256_srli_epi32(ADD(MUL(top, ny), MUL(bot, fy)), 16));
	}
}

static AVX2 int glow_outer_avx2(const GlowJob* j, const uint8_t* lv, const uint32_t* s, uint32_t* out, int w)
{
	const __m256i z = _mm256_setzero_si256(), k256 = _mm256_set1_epi16(256), k255 = _mm256_set1_epi8(-1);
	int x = 0;
	for (; x + 8 <= w; x += 8)
	{
		__m256i o = _mm256_i32gather_epi32((const int*) j->effect, load8_bytes(lv + x), 4);
		const __m256i d = _mm256_loadu_si256((const __m256i*) (s + x));
		if (j->knockout) o = mul255_8(o, _mm256_xor_si256(alpha4(d), k255));
		else if (!j->hide)
		{
			const __m256i a = alpha4(d);
			__m256i lo = _mm256_mullo_epi16(_mm256_unpacklo_epi8(o, z), _mm256_sub_epi16(k256, _mm256_unpacklo_epi8(a, z)));
			__m256i hi = _mm256_mullo_epi16(_mm256_unpackhi_epi8(o, z), _mm256_sub_epi16(k256, _mm256_unpackhi_epi8(a, z)));
			o = _mm256_adds_epu8(_mm256_packus_epi16(_mm256_srli_epi16(lo, 8), _mm256_srli_epi16(hi, 8)), d);
		}
		_mm256_storeu_si256((__m256i*) (out + x), o);
	}
	return x;
}

static uint32_t glow_px(const GlowJob* j, int level, uint32_t d)
{
	const uint32_t o = j->effect[level], da = d >> 24;
	uint32_t r = 0;
	if (j->inner)
	{
		if (j->knockout || j->hide) return scale_px(o, da);   // (x * a + 127) / 255 = nearest
		if (da == 0) return 0;
		for (int i = 0; i < 3; i++)
		{
			const uint32_t sc = umin(255, (ch(d, i) * FLASH_PREMUL_FACTOR[da] + 32768u) >> 16);
			const uint32_t v = umin(255, (ch(o, i) * 256 + sc * (256 - (o >> 24))) >> 8);
			r |= div255r(v * da) << (8 * i);
		}
		return r | da << 24;
	}
	if (j->knockout) return scale_px(o, 255 - da);
	if (j->hide) return o;
	for (int i = 0; i < 4; i++) r |= umin(255, ((ch(o, i) * (256 - da)) >> 8) + ch(d, i)) << (8 * i);
	return r;
}

static void glow_rows(void* arg, int y0, int y1)
{
	const GlowJob* j = (const GlowJob*) arg;
	const int w = j->src->w;
	uint8_t* lv = (uint8_t*) scratch(3, (size_t) w + 16);
	if (lv == NULL) return;
	for (int y = y0; y < y1; y++)
	{
		// x0 .. x1: both sample columns inside the box, both sample rows too
		int x0 = 0, x1 = 0;
		const int qy = y + j->iy - j->by0;
		if (g_avx2 && qy >= 0 && qy + 1 < j->bh)
		{
			x0 = imin(imax(j->bx0 - j->ix, 0), w);
			x1 = imin(j->bx0 + j->bw - 1 - j->ix, w);
			x1 = x1 > x0 ? x0 + ((x1 - x0) & ~7) : x0;
		}
		if (x1 > x0) level_mid_avx2(j, y, x0, x1, lv);
		for (int x = 0; x < x0; x++) lv[x] = (uint8_t) level_at(j, x, y);
		for (int x = x1; x < w; x++) lv[x] = (uint8_t) level_at(j, x, y);
		const uint32_t* s = j->src->px + (size_t) y * j->src->stride;
		uint32_t* out = j->dst->px + (size_t) y * j->dst->stride;
		int x = g_avx2 && !j->inner ? glow_outer_avx2(j, lv, s, out, w) : 0;
		for (; x < w; x++) out[x] = glow_px(j, lv[x], s[x]);
	}
}

static void filter_compose(SoftImg* dst, const SoftImg* src, float bx, float by, float strength, int quality,
                           uint32_t rgb, float alpha, float off_x, float off_y, int inner, int knockout, int hide)
{
	const int w = src->w, h = src->h;
	if (w <= 0 || h <= 0) return;
	Kernel kx, ky;
	const int q = imin(quality, 15);
	const int has_x = q > 0 && kernel_make(bx, &kx), has_y = q > 0 && kernel_make(by, &ky);

	GlowJob j;
	j.dst = dst; j.src = src; j.inner = inner; j.knockout = knockout; j.hide = hide;
	// An inner filter blurs the inverted alpha, so "nothing" is 255 there.
	j.outside = inner ? 255 : 0;
	// past the image either way is the same: keeps the sums below in range
	off_x = fminf(fmaxf(off_x, -65536.0f), 65536.0f);
	off_y = fminf(fmaxf(off_y, -65536.0f), 65536.0f);
	const long sx = lround((double) off_x * 256.0), sy = lround((double) off_y * 256.0);
	j.ix = (int) (sx >> 8); j.fx = (int) (sx & 255);
	j.iy = (int) (sy >> 8); j.fy = (int) (sy & 255);

	const uint32_t ca = (uint32_t) lroundf(fminf(fmaxf(alpha, 0.0f), 1.0f) * 255.0f);
	const uint32_t base = mk(div255r(((rgb >> 16) & 255) * ca), div255r(((rgb >> 8) & 255) * ca), div255r((rgb & 255) * ca), ca);
	for (int i = 0; i < 256; i++)
	{
		const float a = fminf(fmaxf((float) i * strength + 0.0001f, 0.0f), 255.0f);
		j.effect[i] = scale_px(base, (uint32_t) a);
	}

	SoftRect r;
	if (painted_box(src, 0xFF000000u, &r))
	{
		const int gx = has_x ? q * (kx.m + 1) : 0, gy = has_y ? q * (ky.m + 1) : 0;
		// one more than the reach, so the box edge is flat where it is not the image's
		j.bx0 = imax(r.x0 - gx - 1, 0); j.by0 = imax(r.y0 - gy - 1, 0);
		j.bw = imin(r.x1 + gx + 1, w) - j.bx0; j.bh = imin(r.y1 + gy + 1, h) - j.by0;
	}
	else
	{
		r.y0 = r.y1 = 0;
		j.bx0 = j.by0 = 0; j.bw = j.bh = 0;
	}
	uint8_t* plane = (uint8_t*) scratch(0, (size_t) j.bw * j.bh + 16);
	if (plane == NULL) return;
	const uint32_t flip = inner ? 255 : 0;
	for (int y = 0; y < j.bh; y++)
	{
		const uint32_t* s = src->px + (size_t) (y + j.by0) * src->stride + j.bx0;
		uint8_t* p = plane + (size_t) y * j.bw;
		for (int x = 0; x < j.bw; x++) p[x] = (uint8_t) ((s[x] >> 24) ^ flip);
	}
	if (j.bw > 0 && (has_x || has_y))
		blur_box(plane, j.bw, j.bw, j.bh, 1, r.y0 - j.by0, r.y1 - j.by0, has_x, &kx, has_y, &ky, q);
	j.plane = plane;
	split(glow_rows, &j, 0, h, (int64_t) w * h);
}

void soft_glow(SoftImg* dst, const SoftImg* src, float bx, float by, float strength, int quality,
               uint32_t rgb, float alpha, int inner, int knockout)
{
	filter_compose(dst, src, bx, by, strength, quality, rgb, alpha, 0.0f, 0.0f, inner, knockout, 0);
}

void soft_shadow(SoftImg* dst, const SoftImg* src, float bx, float by, float strength, int quality,
                 uint32_t rgb, float alpha, float angle_rad, float distance, int inner,
                 int knockout, int hide_object)
{
	// the shadow moves forward, so the blur is read backward
	filter_compose(dst, src, bx, by, strength, quality, rgb, alpha,
	               -(cosf(angle_rad) * distance), -(sinf(angle_rad) * distance), inner, knockout, hide_object);
}

// ---------------------------------------------------------------- colour matrix

typedef struct
{
	SoftImg* img; const float* m;
	int32_t coef[4][4], off[4];
	uint32_t empty;                  // what a transparent pixel becomes
} CmJob;

static uint32_t cm_px(const CmJob* j, uint32_t p, int alone)
{
	const uint32_t a = p >> 24;
	if (a == 0) return j->empty;
	const uint32_t f = FLASH_PREMUL_FACTOR[a];
	const uint32_t s[4] = { flash_cm_unmul(ch(p, 0), f), flash_cm_unmul(ch(p, 1), f), flash_cm_unmul(ch(p, 2), f), a };
	uint32_t o[4];
	for (int k = 0; k < 4; k++) o[k] = flash_cm_row(s, j->m + 5 * k, alone);
	return mk(o[0] * o[3] / 255, o[1] * o[3] / 255, o[2] * o[3] / 255, o[3]);
}

static void cm_pair(const CmJob* j, uint32_t* row, int x, int w)
{
	const uint32_t l = row[x], r = x + 1 < w ? row[x + 1] : 0;
	const int alone = (l >> 24) == 0 || (r >> 24) == 0;
	row[x] = cm_px(j, l, alone);
	if (x + 1 < w) row[x + 1] = cm_px(j, r, alone);
}

// Eight pixels at a time in fixed point; then the pairs with a transparent pixel are redone.
static AVX2 int cm_row_avx2(const CmJob* j, uint32_t* row, int w)
{
	const __m256i c255 = _mm256_set1_epi32(255), z = _mm256_setzero_si256();
	const __m256i empty = _mm256_set1_epi32((int) j->empty);
	int x = 0;
	for (; x + 8 <= w; x += 8)
	{
		const __m256i p = _mm256_loadu_si256((const __m256i*) (row + x));
		const __m256i a = _mm256_srli_epi32(p, 24);
		const int clear = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpeq_epi32(a, z)));
		if (clear == 0xFF) { _mm256_storeu_si256((__m256i*) (row + x), empty); continue; }
		const __m256i f = _mm256_i32gather_epi32((const int*) FLASH_PREMUL_FACTOR, a, 4);
		__m256i s[4];
		for (int c = 0; c < 3; c++)
		{
			const __m256i v = _mm256_and_si256(_mm256_srli_epi32(p, 8 * c), c255);
			s[c] = _mm256_min_epu32(c255, _mm256_srli_epi32(ADD(MUL(v, f), _mm256_set1_epi32(0xFFFF)), 16));
		}
		s[3] = a;
		__m256i o[4];
		for (int k = 0; k < 4; k++)
		{
			__m256i v = _mm256_set1_epi32(j->off[k] + 4);
			for (int c = 0; c < 4; c++) v = ADD(v, _mm256_srai_epi32(MUL(_mm256_set1_epi32(j->coef[k][c]), s[c]), 8));
			o[k] = _mm256_min_epi32(c255, _mm256_max_epi32(z, _mm256_srai_epi32(v, 3)));
		}
		__m256i out = _mm256_slli_epi32(o[3], 24);
		for (int c = 0; c < 3; c++) out = _mm256_or_si256(out, _mm256_slli_epi32(DIV255F(MUL(o[c], o[3])), 8 * c));
		if (clear == 0) { _mm256_storeu_si256((__m256i*) (row + x), out); continue; }
		uint32_t fixed[8];
		_mm256_storeu_si256((__m256i*) fixed, out);
		for (int i = 0; i < 8; i += 2)
		{
			if ((clear >> i) & 3) cm_pair(j, row, x + i, w);
			else memcpy(row + x + i, fixed + i, 8);
		}
	}
	return x;
}

static void cm_rows(void* arg, int y0, int y1)
{
	const CmJob* j = (const CmJob*) arg;
	const int w = j->img->w;
	for (int y = y0; y < y1; y++)
	{
		uint32_t* row = j->img->px + (size_t) y * j->img->stride;
		for (int x = g_avx2 ? cm_row_avx2(j, row, w) : 0; x < w; x += 2) cm_pair(j, row, x, w);
	}
}

void soft_color_matrix(SoftImg* img, const float m[20])
{
	if (flash_cm_is_identity(m)) return;
	CmJob j;
	j.img = img; j.m = m;
	for (int k = 0; k < 4; k++)
	{
		for (int c = 0; c < 4; c++) j.coef[k][c] = flash_cm_coef(m[5 * k + c]);
		j.off[k] = (int32_t) fmin(fmax(floor((double) m[5 * k + 4] * 8.0), -5e8), 5e8);
	}
	double rg = (double) m[4] + (double) m[9];
	if (rg >= 256.0) rg -= 256.0 * floor(rg / 256.0);
	const uint32_t r = (uint32_t) (fmin(fmax(rg, 0.0), 255.0) + 0.5);
	const uint32_t b = (uint32_t) (fmin(fmax((double) m[14], 0.0), 255.0) + 0.5);
	const uint32_t a = (uint32_t) (fmin(fmax((double) m[19], 0.0), 255.0) + 0.5);
	j.empty = mk(div255r(r * a), 0, div255r(b * a), a);
	split(cm_rows, &j, 0, img->h, (int64_t) img->w * img->h);
}
