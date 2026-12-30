"""BBR_SMALL: small drawing programs for shapes (0 = as before).

fs_main can draw anything, and is slow for it. Three programs draw what the scan makes of most shapes,
with the same sums in the same order:
  fs_flat  rects of one colour
  fs_band  those, and bands (HQS_FS_BAND) of one list of spans
  fs_item  those, bands with one quad per item, and gradients
small_pick chooses from the corners of a draw. Bitmaps, triangles that were not scanned, masks, blend modes
and ALPHA layers keep their own programs. Every corner has style bit 0x80000, so no mask is read (HQM_FS).
"""


def slots(line, table):
    """The 16 slots of a band, each at a fixed place; k is the same for the whole quad."""
    out = []
    groups = [(0, 1), (1, 2), (2, 4), (4, 8), (8, 12), (12, 16)]
    for a, b in groups:
        if a:
            out.append(f"  if (k > {a}) {{")
        for s in range(a, b):
            at = "0" if s == 0 else f"min({s}, k - 1)"
            out.append("  " + line.replace("@", str(s)).replace("AT", at))
        if table:
            out.append("  if (tab != 0) {")
            for s in range(a, b):
                at = "0" if s == 0 else f"min({s}, k - 1)"
                out.append(f"    sum += q{s} * hqd[tab + {at}].yzw;")
            out.append("  }")
    out.append("  " + "}" * (len(groups) - 1))
    return out


# A slot past k is read as the last one and counts nothing.
PLAIN = "let q@ = select(0u, sm_count(hqd[row + AT], x), @ < k); all += q@;"
ITEM = ("{ let q = select(0u, sm_count(hqd[row + AT], x), @ < k); let t = hqd[tab + AT]; let j = t.x & 0xFFu;"
        " all += q; sum += q * t.yzw; mine += select(0u, q, j == me); later += select(0u, q, j > me);"
        " first = min(first, select(99u, j, q != 0u)); top = max(top, select(0u, j, q != 0u));"
        " ramp = ramp | select(0u, (t.x & 0x100u) ^ 0x100u, q != 0u); }")

HEAD = '''
struct FragmentInput {
  @builtin(position) position: vec4f,
  @location(0) @interpolate(flat) v_style_type: u32,
  @location(1) @interpolate(flat) v_style_id: u32,
  @location(2) v_args: vec4f,
  @location(3) @interpolate(flat) v_cxform_id: u32,
  @location(4) @interpolate(flat) v_mip_step: vec4i,
  @location(5) @interpolate(flat) v_mip_base: vec4i,
  @location(6) @interpolate(flat) v_mip_size: vec2u,
  @location(7) @interpolate(flat) v_band: vec4i,
};
struct SmPaint { color: vec4f, cov: u32 };
fn focal_radial_t(p: vec2f, f: f32, mode: f32) -> f32 {
  let uv = p / 256.0;
  var d = vec2f(f, 0.0) - uv;
  let l = length(d);
  if (l < 0.00001) { return 0.0; }
  d = d / l;
  let denom = sqrt(max(1.0 - f * f * d.y * d.y, 0.0)) + f * d.x;
  if (abs(denom) < 0.00001) { return 0.0; }
  return spread_index(round(l / denom * 256.0), mode);
}
fn sample_gradient(t: f32, row: i32) -> vec4f {
  return textureLoad(gradient_tex, vec2i(i32(clamp(t, 0.0, 0.999) * 256.0), row), 0);
}
fn sm_count(r: vec4u, x: i32) -> u32 {
  let c = clamp(vec4i(r >> vec4u(16u)) - x, vec4i(0), vec4i(4)) - clamp(vec4i(r & vec4u(0xFFFFu)) - x, vec4i(0), vec4i(4));
  return u32(c.x + c.y + c.z + c.w);
}
// sum / all in whole numbers: half a part more is never a whole one more
fn sm_mean(sum: vec3u, all: u32) -> vec4f {
  let m = vec3u(floor((vec3f(sum) + 0.5) / f32(max(all, 1u))));
  return unpack4x8unorm(m.x | (m.y << 8u) | (m.z << 16u) | 0xFF000000u);
}
'''

# After HEAD, with the tint in between. Slot 0 leaves a colour as it is (small_pick has looked).
TAIL = '''
fn sm_tint(color: vec4f, id: u32) -> vec4f {
  if ((id & 0xFFFFu) == 0u) { return max(color, vec4f(0.0)); }
  return apply_cxform(color, id & 0xFFFFu);
}
// HQS_FS without branches on the pixel. l > 0: a px of "advanced" text, the same over a whole quad.
fn sm_end(color: vec4f, part: f32, whole: bool, l: i32, id: u32) -> vec4f {
  let layer = (id & 0x8000000u) != 0u;
  let p = floor(color.a * 255.0 + 0.01);
  let a = floor(color.a * 255.0 + 0.01) * part;
  var full = color;
  var c: vec3f;
  var ha: f32;
  if (layer) {
    ha = max(floor(a + 0.01), 1.0);
    let s = floor(round(color.rgb * 255.0) * (p + 1.0) / 256.0);
    c = floor(s * part + 0.01);
    full = vec4f(s / max(p, 1.0), color.a);
  } else {
    ha = max(ceil(a - 0.01), 1.0);
    let g = vec3f((vec3u(u32(hq_stage[2].z)) >> vec3u(16u, 8u, 0u)) & vec3u(255u));
    c = clamp(floor(color.rgb * a + g * (1.0 - a / 255.0) + 0.01) - round(g * (255.0 - ha) / 255.0), vec3f(0.0), vec3f(ha));
    if (l > 0 && p == 255.0) {
      let gi = vec3i(g); let to = gi + (((vec3i(round(color.rgb * 255.0)) - gi + select(vec3i(0), vec3i(1), gi == vec3i(255))) * l) >> vec3u(8u));
      c = clamp(vec3f(to) - round(g * (255.0 - ha) / 255.0), vec3f(0.0), vec3f(ha));
    }
  }
  return select(vec4f(0.0), select(vec4f(c / ha, ha / 255.0), full, whole), color.a > 0.0);
}
@fragment
fn fs_flat(in: FragmentInput) -> @location(0) vec4f {
  let id = in.v_cxform_id;
  let cov = (id >> 16u) & 0x7FFu;
  let color = sm_tint(in.v_args, id);
  if (cov == 0u && (id & 0x8000000u) == 0u) { return select(vec4f(0.0), color, color.a > 0.0); }
  let l = i32(cov) - 1024;
  let part = select(f32(cov) / 1024.0, f32(l - select(0, 1, l >= 128)) / 255.0, l > 0);
  return sm_end(color, part, cov == 0u, l, id);
}
fn sm_plain(in: FragmentInput, px: vec2i) -> SmPaint {
  let x = 4 * px.x + in.v_band.y;
  let k = in.v_band.z & 0xFF; let row = in.v_band.x + px.y * k; let tab = in.v_band.w;
  var all = 0u; var sum = vec3u(0u);
PLAIN_SLOTS
  if (all == 0u) { discard; }
  var color = in.v_args;
  if (tab != 0) { color = sm_mean(sum, all); }
  return SmPaint(color, select(all * 64u, (in.v_cxform_id >> 16u) & 0x7FFu, all >= 16u));
}
fn sm_item(in: FragmentInput, px: vec2i) -> SmPaint {
  let x = 4 * px.x + in.v_band.y;
  let k = in.v_band.z & 0xFF; let row = in.v_band.x + px.y * k; let tab = in.v_band.w;
  let me = u32(in.v_band.z >> 8u) & 0xFFu;
  var all = 0u; var sum = vec3u(0u); var mine = 0u; var later = 0u; var first = 99u; var top = 0u; var ramp = 0u;
ITEM_SLOTS
  let mixed = first < top && ramp == 0u;
  if (select(mine == 0u, me != first, mixed)) { discard; }
  // items may lie over each other: with nothing left of the pixel this one is painted whole, as before
  let left = 16 - i32(later);
  let cv = u32(floor((f32(2048 * i32(mine) + left) + 0.5) / f32(2 * max(left, 1))));
  let own = select(cv, 0u, cv >= 1024u || left <= 0);
  return SmPaint(select(in.v_args, sm_mean(sum, all), mixed), select(own, select(all * 64u, 0u, all >= 16u), mixed));
}
@fragment
fn fs_band(in: FragmentInput) -> @location(0) vec4f {
  var s = SmPaint(in.v_args, (in.v_cxform_id >> 16u) & 0x7FFu);
  if (in.v_band.z != 0) { s = sm_plain(in, vec2i(floor(in.position.xy))); }
  return sm_end(sm_tint(s.color, in.v_cxform_id), f32(s.cov) / 1024.0, s.cov == 0u, 0, in.v_cxform_id);
}
// walk_t's place in the ramp, in 1/32768, when the run starts at px.x - back
fn sm_walk(w: vec4i, px: vec2i, back: i32) -> i32 {
  let a = bitcast<f32>(w.x); let c = bitcast<f32>(w.y);
  let ai = floor(a); let ci = floor(c);
  let x0 = px.x - back;
  let f = (a - ai) * f32(x0) + (c - ci) * f32(px.y);
  let r = i32(ai) * x0 + i32(ci) * px.y + i32(floor(f));
  let q = fract(f);
  let up = q > 0.5 || (q == 0.5 && r >= 0);
  return r + select(0, 1, up) + w.w + i32(ai) * back;
}
fn sm_linear(in: FragmentInput, px: vec2i) -> f32 {
  let w = in.v_mip_step;
  if ((in.v_band.z & 0x40000000) == 0) { return walk_t(w, px, in.v_args.w); }
  // Where the run starts moves the place by less than 1/128 of an entry, so it is looked for (hqs_run_x0, slow)
  // only next to the border between two entries. 2: more than the rounding of f can do.
  let lo = (sm_walk(w, px, 255) - 2) >> 15u; let hi = (sm_walk(w, px, 0) + 2) >> 15u;
  if (lo == hi) { return spread_index(f32(lo), in.v_args.w); }
  let k = in.v_band.z & 0xFF;
  let x0 = hqs_run_x0(in.v_band.x + px.y * k, k, in.v_band.w, 4 * px.x + in.v_band.y) - (in.v_band.y >> 2u);
  return walk_t(vec4i(w.xy, x0, w.w), px, in.v_args.w);
}
@fragment
fn fs_item(in: FragmentInput) -> @location(0) vec4f {
  let px = vec2i(floor(in.position.xy));
  var s = SmPaint(in.v_args, (in.v_cxform_id >> 16u) & 0x7FFu);
  if ((in.v_band.z & 0x40000000) != 0) { s = sm_item(in, px); }
  else if (in.v_band.z != 0) { s = sm_plain(in, px); }
  let kind = in.v_style_type & 0xFFu;
  if (kind != 0u) {
    var t: f32;
    if (kind == 0x10u) {
      if (in.v_mip_size.y == 1u) { t = sm_linear(in, px); } else { t = linear_t(in.v_args); }
    } else {
      let p = radial_pos(in.v_args.xy, in.v_mip_step, in.v_mip_base.xy, in.v_mip_size.y, floor(in.position.xy));
      if (kind == 0x12u) { t = radial_t(p, in.v_args.w); } else { t = focal_radial_t(p, in.v_args.z, in.v_args.w); }
    }
    s.color = sample_gradient(t, i32(in.v_style_id));
  }
  return sm_end(sm_tint(s.color, in.v_cxform_id), f32(s.cov) / 1024.0, s.cov == 0u, 0, in.v_cxform_id);
}
'''


def c_text(s):
    """WGSL as C string pieces, without its comments."""
    rows = (r.split("//")[0].rstrip() for r in s.splitlines())
    return "".join('"%s\\n"\n' % r.replace("\\", "\\\\").replace('"', '\\"') for r in rows if r)


def shader():
    tail = TAIL.replace("PLAIN_SLOTS", "\n".join(slots(PLAIN, True))).replace("ITEM_SLOTS", "\n".join(slots(ITEM, False)))
    return ('static const char* small_wgsl =\n"@group(0) @binding(4) var<storage, read> cxforms: array<vec4f>;\\n"\n'
            'HQS_FS_DATA\nHQS_FS_STAGE\n"@group(2) @binding(0) var gradient_tex: texture_2d<f32>;\\n"\n'
            "GRADIENT_INDEX_FNS\nGRAD_WALK_FN\nHQS_RUN_FN\n" + c_text(HEAD) +
            '"fn apply_cxform(color: vec4f, cxform_id: u32) -> vec4f {\\n"\n'
            '"  let ci = cxform_id * 5u;\\n"\n'
            '"  let mult = mat4x4f(cxforms[ci], cxforms[ci+1u], cxforms[ci+2u], cxforms[ci+3u]);\\n"\n'
            '"  let add = cxforms[ci+4u];\\n"\n'
            'CXFORM_OUT("clamp(mult * color + add, vec4f(0.0), max(color, vec4f(1.0)))")\n"}\\n"\n' + c_text(tail) + ";\n")


MAKE = r'''#if MSAA_SAMPLES != 1 && HIGH_SCAN
#define SMALL 1
// --- small_*: programs that draw only what the scan makes of colours and gradients (tools/patch_small.py) ---
''' + "@SHADER@" + r'''
static WGPURenderPipeline g_small[3][2];   // [fs_flat, fs_band, fs_item][stencil test]
static void small_free(void)
{
	for (int i = 0; i < 6; i++)
		if (g_small[i / 2][i % 2] != NULL) { wgpuRenderPipelineRelease(g_small[i / 2][i % 2]); g_small[i / 2][i % 2] = NULL; }
}
// `rp`: the description of the ordinary draw pipelines.
static void small_create(WebGPURenderContext* ctx, WGPURenderPipelineDescriptor rp,
                         const WGPUDepthStencilState* normal, const WGPUDepthStencilState* test)
{
	const char* e = getenv("BBR_SMALL");
	if ((e != NULL && atoi(e) == 0) || !edge_scan_on()) return;
	static const char* const entry[3] = { "fs_flat", "fs_band", "fs_item" };
	WGPUFragmentState fs = *rp.fragment;
	fs.module = create_shader(ctx->device, small_wgsl, "small_shader");
	rp.fragment = &fs;
	for (int i = 0; i < 6; i++)
	{
		fs.entryPoint = WGPU_LABEL(entry[i / 2]);
		rp.label = WGPU_LABEL(entry[i / 2]);
		rp.depthStencil = i % 2 ? test : normal;
		g_small[i / 2][i % 2] = BBR_TIMED(&rp, wgpuDeviceCreateRenderPipeline(ctx->device, &rp));
	}
	wgpuShaderModuleRelease(fs.module);
}
#else
#define SMALL 0
#endif
'''

PICK = r'''#if SMALL
// Binds the smallest program that draws the n vertices at v just as the bound one does. rows: where the places
// of the bands count from, row_n of them. Returns the pipeline to go back to, or NULL.
static WGPURenderPipeline small_bind(WebGPURenderContext* ctx, const u32* v, size_t n, const u32* rows, size_t row_n, u32 row_base, u32 cxform_id)
{
	const WGPURenderPipeline was = g_rp.pipe;
	const int test = was == ctx->stencil_test_pipeline;
	if (g_small[2][test] == NULL || v == NULL || n == 0 || was == NULL || (!test && was != ctx->render_pipeline)) return NULL;
	if ((cxform_id & 0xFFFFu) == 0)
	{
		// The programs take slot 0 for "no change".
		static const float same[20] = { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
		if (hqs_cx_cap > 0 && !isnan(hqs_cx_alpha[0])) return NULL;   // written in play
		if (ctx->cxform_data == NULL || ctx->cxform_data_size < sizeof(same)) return NULL;
		for (int i = 0; i < 20; i++) if (((const float*) ctx->cxform_data)[i] != same[i]) return NULL;
	}
	int band = 0, item = 0, text = 0;
	u32 last = ~0u;
	for (size_t i = 0; i < n; i++)
	{
		const u32 x = v[i * 4 + 2], y = v[i * 4 + 3], kind = x & 0xFFu;
		if ((x & 0x80000u) == 0) return NULL;
		if (kind == 0x10u || kind == 0x12u || kind == 0x13u) item = 1;
		else if (kind > 1u) return NULL;
		if ((x & 0xA0000u) != 0xA0000u) { text |= ((x >> 20) & 0x7FFu) > 1024u; continue; }
		band = 1;
		if (y == last) continue;
		last = y;
		if (rows == NULL || y < row_base || y - row_base >= row_n) return NULL;
		item |= (rows[(size_t) (y - row_base) * 4 + 1] & 0x40000000u) != 0;
	}
	if (text && (band || item)) return NULL;
	wgpuRenderPassEncoderSetPipeline(ctx->render_pass, g_small[item ? 2 : band][test]);
	return was;
}
#endif
'''

STEPS = [
    ("static void create_pipelines(WebGPURenderContext* ctx)\n{\n",
     MAKE + "static void create_pipelines(WebGPURenderContext* ctx)\n{\n"),
    ("\tassert(ctx->stencil_test_pipeline != NULL);\n",
     "\tassert(ctx->stencil_test_pipeline != NULL);\n#if SMALL\n\tsmall_create(ctx, rp_desc, &ds_normal, &ds_test);\n#endif\n"),
    ("\tif (ctx->render_pipeline)\n\t\twgpuRenderPipelineRelease(ctx->render_pipeline);\n",
     "#if SMALL\n\tsmall_free();\n#endif\n\tif (ctx->render_pipeline)\n\t\twgpuRenderPipelineRelease(ctx->render_pipeline);\n"),
    ("static void hqs_draw(WebGPURenderContext* ctx, const u32* v, size_t n, const u32* r, size_t rn,",
     PICK + "static void hqs_draw(WebGPURenderContext* ctx, const u32* v, size_t n, const u32* r, size_t rn,"),
    ("\tconst int premul = fill_premul_bind(ctx, v, n);\n"
     "\twgpuRenderPassEncoderDraw(ctx->render_pass, (u32) n, 1, 0, transform_id | (cxform_id << 16));\n"
     "\tif (premul) restore_draw_pipeline(ctx);\n",
     "\tconst int premul = fill_premul_bind(ctx, v, n);\n"
     "#if SMALL\n\tconst WGPURenderPipeline big = premul ? NULL : small_bind(ctx, v, n, r, rn, 0, cxform_id);\n#endif\n"
     "\twgpuRenderPassEncoderDraw(ctx->render_pass, (u32) n, 1, 0, transform_id | (cxform_id << 16));\n"
     "#if SMALL\n\tif (big != NULL) wgpuRenderPassEncoderSetPipeline(ctx->render_pass, big);\n#endif\n"
     "\tif (premul) restore_draw_pipeline(ctx);\n"),
    ("\twgpuRenderPassEncoderDraw(ctx->render_pass, (u32)num_verts, 1, 0, packed_id);\n",
     "#if SMALL\n"
     "\tconst WGPURenderPipeline big = premul ? NULL : small_bind(ctx, fill_v, num_verts, ctx->dyn_vtx_staging,\n"
     "\t\tctx->dynamic_vertex_used, ctx->dynamic_vertex_base, cxform_id);\n#endif\n"
     "\twgpuRenderPassEncoderDraw(ctx->render_pass, (u32)num_verts, 1, 0, packed_id);\n"
     "#if SMALL\n\tif (big != NULL) wgpuRenderPassEncoderSetPipeline(ctx->render_pass, big);\n#endif\n"),
]


def apply(t):
    for old, new in STEPS:
        n = t.count(old)
        assert n == 1, f"patch_small: {n} of {old[:60]!r}"
        t = t.replace(old, new.replace("@SHADER@", shader()))
    return t
