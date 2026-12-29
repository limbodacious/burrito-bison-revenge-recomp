"""Makes the drawing cheaper for the graphics card without changing a pixel, so that its driver is not
reset (event 4101). Runs after patch_draw.apply and patch_warm.apply.

1. Every shader loop whose count comes from a buffer or a uniform gets the constant limit the CPU keeps:
   a band has at most 16 slots and items (HQS_SLOTS_MAX), a box blur at most 127 texels on a side
   (blur_box_kernel caps the window at 255). The row stride of a band stays the unclamped count.
2. Stencil mask writes have colour writes off, so only the discards of shade_main matter: those of the
   bands (HQS_FS_BAND) and of a smoothed bitmap's outline (BITMAP_OBJ_FS). fs_mask does those alone:
   no texture reads, no paint, no hqs_run_x0.
3. hqs_run_x0 compared the two signatures of neighbouring pixels by reading every slot twice; hqs_edge
   reads each once and compares the same two integers."""

# fs_mask's copy of the discards in HQS_FS_BAND. HQ_PICK does not nest, so it is a macro of its own.
MASK_BAND = r'''#define HQS_MASK_BAND HQ_PICK("  if (in.v_band.z != 0) {\n" \
"    let px = vec2i(floor(in.position.xy)); let x = 4 * px.x + in.v_band.y;\n" \
"    let k = in.v_band.z & 0xFF; let row = in.v_band.x + px.y * k;\n" \
"    let by_item = (in.v_band.z & 0x40000000) != 0;\n" \
"    var n: array<u32, 17>; var all = 0u; var flat = true;\n" \
"    for (var s = 0; s < min(k, 16); s++) {\n" \
"      let r = hqd[row + s];\n" \
"      let c = clamp(vec4i(r >> vec4u(16u)) - x, vec4i(0), vec4i(4)) - clamp(vec4i(r & vec4u(0xFFFFu)) - x, vec4i(0), vec4i(4));\n" \
"      let q = u32(c.x + c.y + c.z + c.w);\n" \
"      if (q == 0u) { continue; }\n" \
"      all += q;\n" \
"      if (by_item) { let tag = hqd[in.v_band.w + s].x; n[tag & 0xFFu] += q; flat = flat && (tag & 0x100u) != 0u; }\n" \
"    }\n" \
"    if (!by_item) {\n" \
"      if (all == 0u) { discard; }\n" \
"    } else {\n" \
"      let me = u32(in.v_band.z >> 8u) & 0xFFu; let g = u32(in.v_band.z >> 16u) & 0xFFu;\n" \
"      var first = 99u; var many = false;\n" \
"      for (var j = 0u; j < min(g, 16u); j++) {\n" \
"        if (n[j] != 0u) { if (first == 99u) { first = j; } else { many = true; } }\n" \
"      }\n" \
"      if (many && flat) { if (me != first) { discard; } }\n" \
"      else if (n[me] == 0u) { discard; }\n" \
"    }\n" \
"  }\n", "")
'''

STEPS = [
    # --- hqs_run_x0 (also one of the loop limits)
    (r'''HQ_PICK("fn hqs_sig(row: i32, k: i32, tab: i32, p: i32) -> vec4u {\n" \
"  var o = vec4u(0u);\n" \
"  for (var s = 0; s < k; s++) {\n" \
"    let r = hqd[row + s];\n" \
"    let lo = vec4u(clamp(vec4i(r & vec4u(0xFFFFu)) - 4 * p, vec4i(0), vec4i(4)));\n" \
"    let hi = vec4u(clamp(vec4i(r >> vec4u(16u)) - 4 * p, vec4i(0), vec4i(4)));\n" \
"    let b = ((vec4u(1u) << hi) - vec4u(1u)) & ~((vec4u(1u) << lo) - vec4u(1u));\n" \
"    let w = (b & vec4u(1u)) | ((b & vec4u(2u)) << vec4u(4u)) | ((b & vec4u(4u)) << vec4u(8u)) | ((b & vec4u(8u)) << vec4u(12u));\n" \
"    o += w * ((hqd[tab + s].x & 0xFFu) + 1u);\n" \
"  }\n" \
"  return o;\n" \
"}\n" \
''', r'''HQ_PICK("fn hqs_bits(l: vec4i, e: vec4i) -> vec4u {\n" \
"  let lo = vec4u(clamp(l, vec4i(0), vec4i(4))); let hi = vec4u(clamp(e, vec4i(0), vec4i(4)));\n" \
"  let b = ((vec4u(1u) << hi) - vec4u(1u)) & ~((vec4u(1u) << lo) - vec4u(1u));\n" \
"  return (b & vec4u(1u)) | ((b & vec4u(2u)) << vec4u(4u)) | ((b & vec4u(4u)) << vec4u(8u)) | ((b & vec4u(8u)) << vec4u(12u));\n" \
"}\n" \
"fn hqs_edge(row: i32, k: i32, tab: i32, p: i32) -> bool {\n" \
"  var a = vec4u(0u); var o = vec4u(0u);\n" \
"  for (var s = 0; s < min(k, 16); s++) {\n" \
"    let r = hqd[row + s]; let tag = (hqd[tab + s].x & 0xFFu) + 1u;\n" \
"    let l = vec4i(r & vec4u(0xFFFFu)) - 4 * p; let e = vec4i(r >> vec4u(16u)) - 4 * p;\n" \
"    a += hqs_bits(l + vec4i(4), e + vec4i(4)) * tag;\n" \
"    o += hqs_bits(l, e) * tag;\n" \
"  }\n" \
"  return any(a != o);\n" \
"}\n" \
'''),
    (r'''"    var b = -2147483647;\n" \
"    for (var s = 0; s < k; s++) {\n" \
''', r'''"    var b = -2147483647;\n" \
"    for (var s = 0; s < min(k, 16); s++) {\n" \
'''),
    (r'''"    if (any(hqs_sig(row, k, tab, b - 1) != hqs_sig(row, k, tab, b))) { return b; }\n" \
''', r'''"    if (hqs_edge(row, k, tab, b)) { return b; }\n" \
'''),
    # --- the loops of a band
    (r'''"    var all = 0u; var sum = vec3u(0u);\n" \
"    for (var s = 0; s < k; s++) {\n" \
''', r'''"    var all = 0u; var sum = vec3u(0u);\n" \
"    for (var s = 0; s < min(k, 16); s++) {\n" \
'''),
    (r'''"      for (var s = 0; s < k; s++) {\n" \
''', r'''"      for (var s = 0; s < min(k, 16); s++) {\n" \
'''),
    (r'''"      for (var j = 0u; j < g; j++) {\n" \
''', r'''"      for (var j = 0u; j < min(g, 16u); j++) {\n" \
'''),
    # --- the two blur passes
    (r'''"    let m = i32(params.m);\n"''', r'''"    let m = min(i32(params.m), 127);\n"'''),
    (r'''"  let m = i32(params.m);\n"''', r'''"  let m = min(i32(params.m), 127);\n"'''),
    # --- the stencil mask's fragment shader
    ('#define HQS_WALK HQ_PICK("vec4i(in.v_mip_step.xy, hq_x0, in.v_mip_step.w)", "in.v_mip_step")\n',
     '#define HQS_WALK HQ_PICK("vec4i(in.v_mip_step.xy, hq_x0, in.v_mip_step.w)", "in.v_mip_step")\n' + MASK_BAND),
    ('#define HQS_RUN_FN ""\n', '#define HQS_RUN_FN ""\n#define HQS_MASK_BAND ""\n'),
    (r'''"fn fs_main(in: FragmentInput) -> @location(0) vec4f { return shade_main(in); }\n"
''', r'''"fn fs_main(in: FragmentInput) -> @location(0) vec4f { return shade_main(in); }\n"
"\n"
// The stencil mask's: what shade_main discards, and nothing else (colour writes are off).
"@fragment\n"
"fn fs_mask(in: FragmentInput) -> @location(0) vec4f {\n"
HQS_MASK_BAND
BITMAP_OBJ_FS
"  return vec4f(0.0);\n"
"}\n"
'''),
    # its own copy of the state: the stencil clear pipeline takes frag_state_masked with another module
    ("\trp_desc.depthStencil = &ds_write;\n\trp_desc.fragment = &frag_state_masked;\n",
     '\trp_desc.depthStencil = &ds_write;\n'
     '\tWGPUFragmentState frag_state_mask = frag_state_masked;\n'
     '\tfrag_state_mask.entryPoint.data = "fs_mask";\n'
     '\tfrag_state_mask.entryPoint.length = 7;\n'
     '\trp_desc.fragment = &frag_state_mask;\n'),
]


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
