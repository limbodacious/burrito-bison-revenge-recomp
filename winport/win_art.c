// Larger copies of the pictures stored inside the game, made at start (tools/patch_paper.py calls these; sharp_art).
// The original keeps nine flat-colour drawings (gates, pink wall, floor bricks) as pictures for a 720 x 480 window:
// fullscreen showed each of their dots as a block. No art is stored here, only the way to redraw it.
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define UP 3
#define SUB 4
static uint32_t rd(const uint8_t* p) { uint32_t v; memcpy(&v, p, 4); return v; }
// Flat-colour art drawn UP times larger: every dot is a mix of at most two of the picture's flat colours, the
// shares are spread smoothly, and each of SUB x SUB points per new dot takes the colour with the largest share.
uint8_t* bbr_art_enlarge(const uint8_t* px, int w, int h, int wrap)
{
	enum { MAXC = 48 };
	uint32_t pal[MAXC]; int np = 0;
	{
		struct { uint32_t c; int n; }* tab = malloc(4096 * sizeof(*tab)); int nt = 0, flat = 0;
		if (tab == NULL) return NULL;
		for (int y = 0; y + 1 < h; y++) for (int x = 0; x + 1 < w; x++)
		{
			const uint8_t* p = px + ((size_t) y * w + x) * 4; const uint32_t c = rd(p);
			if (rd(p + 4) != c || rd(p + w * 4) != c || rd(p + w * 4 + 4) != c) continue;
			int k = 0; while (k < nt && tab[k].c != c) k++;
			if (k == nt) { if (nt == 4096) continue; tab[nt].c = c; tab[nt++].n = 0; }
			tab[k].n++; flat++;
		}
		while (np < MAXC)
		{
			int b = -1;
			for (int k = 0; k < nt; k++) if (tab[k].n >= 6 && (b < 0 || tab[k].n > tab[b].n)) b = k;
			if (b < 0) break;
			pal[np++] = tab[b].c; tab[b].n = 0;
		}
		free(tab);
		if (flat < w * h / 2) return NULL;   // a photo
	}
	if (np == 0) return NULL;
	const size_t n = (size_t) w * h;
	uint8_t* ca = (uint8_t*) malloc(n * 3); uint8_t* out = (uint8_t*) malloc(n * UP * UP * 4);
	if (ca == NULL || out == NULL) { free(ca); free(out); return NULL; }
	uint8_t* cb = ca + n; uint8_t* sh = cb + n;   // colour a, colour b, share of b (0..255)
	for (size_t i = 0; i < n; i++)
	{
		const uint32_t c = rd(px + i * 4); int k = 0;
		while (k < np && pal[k] != c) k++;
		ca[i] = cb[i] = k < np ? (uint8_t) k : 255; sh[i] = 0;
	}
	for (int y = 0; y < h; y++) for (int x = 0; x < w; x++)
	{
		const size_t i = (size_t) y * w + x;
		if (cb[i] != 255) continue;
		const uint8_t* p = px + i * 4;
		uint8_t close[25]; int nn = 0; float best = 1e30f; int ba = 0, bb = 0; float bt = 0;
		for (int r = 1; r <= 3 && nn < 2; r++)
		{
			nn = 0;
			for (int yy = y - r; yy <= y + r; yy++) for (int xx = x - r; xx <= x + r; xx++)
			{
				if (yy < 0 || xx < 0 || yy >= h || xx >= w) continue;
				const size_t j = (size_t) yy * w + xx;
				if (cb[j] == 255 || sh[j] || ca[j] != cb[j]) continue;
				int k = 0; while (k < nn && close[k] != ca[j]) k++;
				if (k == nn && nn < 25) close[nn++] = ca[j];
			}
		}
		for (int pass = 0; pass < 2; pass++)
		{
			// first the colours next to it, then, when none fits, all
			const int m = pass ? np : nn;
			for (int a = 0; a < m; a++) for (int b = a; b < (pass ? a + 1 : m); b++)
			{
				const int A = pass ? a : close[a], B = pass ? b : close[b];
				const uint8_t* q = (const uint8_t*) &pal[A]; const uint8_t* s = (const uint8_t*) &pal[B];
				float dd = 0, dp = 0, e = 0;
				for (int k = 0; k < 4; k++) { const float d = (float) s[k] - q[k]; dd += d * d; dp += d * ((float) p[k] - q[k]); }
				float t = dd > 0 ? dp / dd : 0; t = t < 0 ? 0 : t > 1 ? 1 : t;
				for (int k = 0; k < 4; k++) { const float d = q[k] + t * ((float) s[k] - q[k]) - p[k]; e += d * d; }
				if (pass) e += 100;
				if (e < best) { best = e; ba = A; bb = B; bt = t; }
			}
			if (best < 300) break;
		}
		if (ba == bb || bt * 255 < 1) bb = ba, bt = 0;
		ca[i] = (uint8_t) ba; cb[i] = (uint8_t) bb; sh[i] = (uint8_t) (bt * 254 + 0.5f);
		if (sh[i] == 0) { cb[i] = 254; }   // settled, but not an exact dot
	}
	const int S = UP * SUB; float wt[UP * SUB][4]; int off[UP * SUB];
	for (int k = 0; k < S; k++)
	{
		const float f0 = (k + 0.5f) / S - 0.5f; const int o = f0 < 0 ? -1 : 0; const float f = f0 - o;
		off[k] = o - 1;
		// between a cubic B-spline (soft) and Catmull-Rom (keeps thin lines): Mitchell
		for (int j = 0; j < 4; j++)
		{
			const float d = fabsf(f - (j - 1)), B = 1 / 3.f, C = 1 / 3.f;
			wt[k][j] = d < 1 ? ((12 - 9 * B - 6 * C) * d * d * d + (-18 + 12 * B + 6 * C) * d * d + 6 - 2 * B) / 6
			         : d < 2 ? ((-B - 6 * C) * d * d * d + (6 * B + 30 * C) * d * d + (-12 * B - 48 * C) * d + 8 * B + 24 * C) / 6 : 0;
		}
	}
	const int W = w * UP;
	for (int y = 0; y < h; y++) for (int x = 0; x < w; x++)
	{
		const size_t i = (size_t) y * w + x; size_t idx[25]; int same = 1;
		for (int k = 0; k < 25; k++)
		{
			int yy = y + k / 5 - 2, xx = x + k % 5 - 2;
			if (wrap) { yy = (yy + h) % h; xx = (xx + w) % w; }
			yy = yy < 0 ? 0 : yy >= h ? h - 1 : yy; xx = xx < 0 ? 0 : xx >= w ? w - 1 : xx;
			idx[k] = (size_t) yy * w + xx;
			if (sh[idx[k]] || ca[idx[k]] != ca[i]) same = 0;
		}
		if (same)
		{
			for (int v = 0; v < UP; v++) for (int u = 0; u < UP; u++)
				memcpy(out + ((size_t) (y * UP + v) * W + x * UP + u) * 4, &pal[ca[i]], 4);
			continue;
		}
		uint8_t cls[50]; int nc = 0; float share[50][25];
		for (int k = 0; k < 25; k++) for (int e = 0; e < 2; e++)
		{
			const float s = sh[idx[k]] / 254.f; if (e && s == 0) continue;
			const uint8_t c = e ? cb[idx[k]] : ca[idx[k]]; int q = 0;
			while (q < nc && cls[q] != c) q++;
			if (q == nc) { cls[nc++] = c; memset(share[q], 0, sizeof share[q]); }
			share[q][k] += e ? s : 1 - s;
		}
		float row[50][UP * SUB][5];   // spread sideways first
		for (int q = 0; q < nc; q++) for (int k = 0; k < S; k++) for (int r = 0; r < 5; r++)
		{
			const float* p = share[q] + r * 5 + off[k] + 2;
			row[q][k][r] = wt[k][0] * p[0] + wt[k][1] * p[1] + wt[k][2] * p[2] + wt[k][3] * p[3];
		}
		for (int v = 0; v < UP; v++) for (int u = 0; u < UP; u++)
		{
			int sum[4] = { 0, 0, 0, 0 };
			for (int sv = 0; sv < SUB; sv++) for (int su = 0; su < SUB; su++)
			{
				const int ky = v * SUB + sv, kx = u * SUB + su; int bq = 0; float bv = -9;
				for (int q = 0; q < nc; q++)
				{
					const float* r = row[q][kx] + off[ky] + 2;
					const float t = wt[ky][0] * r[0] + wt[ky][1] * r[1] + wt[ky][2] * r[2] + wt[ky][3] * r[3];
					if (t > bv) { bv = t; bq = q; }
				}
				const uint8_t* c = (const uint8_t*) &pal[cls[bq]];
				for (int k = 0; k < 4; k++) sum[k] += c[k];
			}
			uint8_t* o = out + ((size_t) (y * UP + v) * W + x * UP + u) * 4;
			for (int k = 0; k < 4; k++) o[k] = (uint8_t) ((sum[k] + SUB * SUB / 2) / (SUB * SUB));
		}
	}
	free(ca);
	return out;
}
// A photo (the papers): 3 times the size along a smooth curve, so that its grain has no square dots.
uint8_t* bbr_art_photo(const uint8_t* px, int w, int h)
{
	if (getenv("BBR_PHOTO") != NULL && *getenv("BBR_PHOTO") == '0') return NULL;   // a test
	static const int wt[3][4] = { { -5, 43, 99, -9 }, { 0, 128, 0, 0 }, { -9, 99, 43, -5 } };   // Catmull-Rom at 2/3, 0 and 1/3, of 128
	int16_t* mid = (int16_t*) malloc((size_t) w * 3 * h * 4 * sizeof(int16_t));
	uint8_t* out = (uint8_t*) malloc((size_t) w * h * 36);
	if (mid == NULL || out == NULL) { free(mid); free(out); return NULL; }
	for (int y = 0; y < h; y++) for (int x = 0; x < w * 3; x++)
	{
		const int o = (x + 2) / 3 - 1, *k = wt[x % 3];
		for (int c = 0; c < 4; c++)
		{
			int s = 0;
			for (int j = 0; j < 4; j++) { int q = o + j - 1; q = q < 0 ? 0 : q >= w ? w - 1 : q; s += k[j] * px[((size_t) y * w + q) * 4 + c]; }
			mid[((size_t) y * w * 3 + x) * 4 + c] = (int16_t) (s >> 2);
		}
	}
	for (int y = 0; y < h * 3; y++)
	{
		const int o = (y + 2) / 3 - 1, *k = wt[y % 3]; const int16_t* r[4];
		for (int j = 0; j < 4; j++) { int q = o + j - 1; q = q < 0 ? 0 : q >= h ? h - 1 : q; r[j] = mid + (size_t) q * w * 12; }
		uint8_t* d = out + (size_t) y * w * 12;
		for (int x = 0; x < w * 12; x++)
		{
			const int s = (k[0] * r[0][x] + k[1] * r[1][x] + k[2] * r[2][x] + k[3] * r[3][x] + 2048) >> 12;
			d[x] = (uint8_t) (s < 0 ? 0 : s > 255 ? 255 : s);
		}
	}
	free(mid);
	return out;
}
// The gates are stacked slices whose outer row of dots is half clear, over a dark back: enlarged, that row became a
// sharp line between the slices. An outer dot that is half clear next to a solid one becomes that solid one.
void bbr_art_edges(uint8_t* px, int w, int h)
{
	if (w < 3 || h < 3) return;
	for (int side = 0; side < 4; side++)
	{
		const int n = side < 2 ? w : h;
		const ptrdiff_t in = (side & 1 ? -1 : 1) * (side < 2 ? w : 1), step = side < 2 ? 1 : w;
		const ptrdiff_t at = side == 1 ? (ptrdiff_t) (h - 1) * w : side == 3 ? w - 1 : 0;
		for (int i = 0; i < n; i++)
		{
			uint8_t* p = px + (at + i * step) * 4;
			if (p[3] != 0 && p[3] != 255 && p[in * 4 + 3] == 255) memcpy(p, p + in * 4, 4);
		}
	}
}
