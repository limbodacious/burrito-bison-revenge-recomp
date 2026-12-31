"""Bands: a shape's picture row is found from where its quad starts, rounded to a whole pixel. When that place falls on
half a pixel (odd picture heights) the start can come out one pixel off, and the row or column at the edge was read
outside the band: a missing line, or a line of another shape. Every reader now stays inside its own band.
Applied last, to render_webgpu.c."""
IO = '"  @location(7) @interpolate(flat) v_band: vec4i,\\n'
ROW = "let row = in.v_band.x + px.y * k;"
X = "let x = 4 * px.x + in.v_band.y;"
X0 = "hqs_run_x0(in.v_band.x + px.y * k, k, in.v_band.w, 4 * px.x + in.v_band.y)"
CR = "clamp(in.v_band.x + px.y * k, in.v_lim.x, in.v_lim.y)"
CX = "clamp(4 * px.x + in.v_band.y, in.v_lim.z, in.v_lim.w)"
def put(t, a, b, n):
    assert t.count(a) == n, f"patch_bands: {t.count(a)} of {a[:60]!r}, want {n}"
    return t.replace(a, b)
def apply(t):
    t = put(t, IO, IO + "  @location(8) @interpolate(flat) v_lim: vec4i,\\n", 2)
    t = put(t, '"  out.v_band = vec4i(0);\\n"', '"  out.v_band = vec4i(0); out.v_lim = vec4i(0);\\n"', 1)
    a = '"    out.v_band = vec4i(at + i32(h.w >> 17u) - o.y * k,'
    t = put(t, a, '"    let r0 = at + i32(h.w >> 17u); let x0 = i32(h.w & 0x1FFFFu);\\n" \\\n'
        '"    out.v_lim = vec4i(r0, r0 + (max(i32(h.z >> 16u), 1) - 1) * k, x0, x0 + 4 * (max(i32(h.z & 0xFFFFu), 1) - 1));\\n" \\\n' + a, 1)
    t = put(t, X0, f"hqs_run_x0({CR}, k, in.v_band.w, {CX})", 1)
    t = put(t, ROW, f"let row = {CR};", 4)
    return put(t, X, f"let x = {CX};", 4)
