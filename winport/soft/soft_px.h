// Pixel routines of the processor renderer (winport/soft). The arithmetic is the one of the
// shaders in render_webgpu.c as the Windows build runs them (MSAA 4, SWF_EXACT_BLEND off).
//
// Images: premultiplied RGBA8 (a uint32 is 0xAABBGGRR), top row first, stride in PIXELS.
// Rectangles: x1, y1 excluded, already clipped by the caller. The AVX2 and plain C paths
// give the same bytes; which runs is chosen once, before main.
#ifndef SOFT_PX_H
#define SOFT_PX_H

#include <stdint.h>

typedef struct { uint32_t* px; int w, h, stride; } SoftImg;
typedef struct { int x0, y0, x1, y1; } SoftRect;
typedef struct { float mul[4]; float add[4]; } SoftCx;  // on straight colour, add in 0..1

// Paint n pixels with one premultiplied colour, source over.
// s = round(colour * cov / 255) on all four channels (cov NULL = 255), then
// dst = min(255, s + round(dst * (255 - s.a) / 255)). "round" is to nearest.
void soft_span_solid(uint32_t* dst, const uint8_t* cov, int n, uint32_t premul_rgba);

// The same with a colour per pixel. dst == src is allowed; other overlap is not.
void soft_span_src(uint32_t* dst, const uint32_t* src, const uint8_t* cov, int n);

// Colour transform in place. A pixel of alpha 0 is left as it is (an alpha offset paints
// nothing). Else, in float: straight = c / a (alpha a / 255), o = straight * mul + add,
// limited to 0..max(straight, 1) (alpha to 0..1), stored = round(o * o.a * 255), round(o.a * 255).
void soft_cx_span(uint32_t* px, int n, const SoftCx* cx);

// Lay src on dst with src's pixel (0,0) at (dx,dy) of dst, inside clip (and inside both images).
// flash_mode: 0/1 normal, 2 layer, 3 multiply, 4 screen, 5 lighten, 6 darken, 7 difference,
// 8 add, 9 subtract, 10 invert, 11 alpha, 12 erase, 13 overlay, 14 hardlight; others = normal.
// alpha < 1 first scales src (the group alpha): modes 0-2, 4, 8, 9 take
// c * floor(alpha * 256 + 0.01) >> 8, the others floor(c * alpha + 0.004).
// Modes 0-2, 4, 8, 9 round as a GPU's blend unit (nearest); 3, 5-7, 10, 13, 14 cut as Flash
// does; 11 and 12 round to nearest and leave dst alone where the source alpha is 0.
// mask: coverage 0..255, first byte at (clip.x0, clip.y0), mask_stride in bytes. Modes 0-2,
// 4, 8, 9 scale the source by it; the others mix dst and the result by it. src must not
// overlap dst.
void soft_blend(SoftImg* dst, const SoftImg* src, int dx, int dy, SoftRect clip, int flash_mode,
                float alpha, const uint8_t* mask, int mask_stride);

// Flash box blur in place, all four channels. bx, by: the FULL window width in target pixels
// (the caller applies the stage scale as (blur - 1) * scale + 1); <= 1 = no blur on that axis,
// capped at 255, 6 significant bits kept. quality = passes (0 = nothing, capped at 15): all
// horizontal passes, then all vertical, each floor(sum / size) as the shader does it.
// Outside the image the edge pixel repeats (as the shader does on its layer), so give the
// image a clear margin of quality * ceil((size - 1) / 2) pixels wherever the blur may spread,
// except at a true stage edge.
void soft_blur(SoftImg* img, float bx, float by, int quality);

// Glow and drop shadow. dst is OVERWRITTEN (not blended) and INCLUDES the object, unless
// knockout or hide_object: it is the finished picture of the filtered object, to be laid
// with soft_blend. dst and src have the same w and h; dst may be exactly src's buffer.
// The margin rule of soft_blur applies to src; what would fall outside is cut off.
// rgb is Flash's 0xRRGGBB (NOT the pixel layout), alpha 0..1 (taken as round(alpha * 255)).
// strength: Flash's value (1 = as blurred). The blurred alpha level L gives the amount
// floor(min(255, L * strength + 0.0001)); effect = mul8(mul8((rgb,255), alpha), amount),
// mul8(x, a) = (x * a + 127) / 255. d = source pixel:
//   outer: ((effect * (256 - d.a)) >> 8) + d;  knockout: mul8(effect, 255 - d.a);
//          hidden: effect alone
//   inner: source-atop on the straight colour, alpha d.a;  knockout or hidden: mul8(effect, d.a)
// angle_rad / distance (target pixels): the shadow lies at +(cos, sin) * distance, sampled
// bilinearly on a 1/256 px grid and cut to a whole level.
void soft_glow(SoftImg* dst, const SoftImg* src, float bx, float by, float strength, int quality,
               uint32_t rgb, float alpha, int inner, int knockout);
void soft_shadow(SoftImg* dst, const SoftImg* src, float bx, float by, float strength, int quality,
                 uint32_t rgb, float alpha, float angle_rad, float distance, int inner,
                 int knockout, int hide_object);

// Flash's ColorMatrixFilter in place (flash_color_matrix.h): 4 rows of r g b a offset,
// offsets in 0..255. Pixels go in pairs at columns (0,1), (2,3), ... of img, so img.px should
// start at an even stage x. Transparent pixels take the offsets too (green's goes into red),
// so pass the object's own box.
void soft_color_matrix(SoftImg* img, const float m[20]);

// Call fn(arg, a, b) over pieces that together cover y0..y1, on the worker threads and the
// caller, and return when all are done. Fewer than 16 rows, a call from inside fn, or a call
// while another thread uses the pool: fn(arg, y0, y1) on the caller.
void soft_parallel(void (*fn)(void* arg, int y0, int y1), void* arg, int y0, int y1);

#endif
