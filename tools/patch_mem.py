"""A moving-picture texture the graphics chip refuses used to be bound anyway, and the next frame ended the game
(seen while loading the arena). Now the old texture stays, a smaller one is tried,
and failing that the picture is left out. The reason is printed, so a crash record or the console carries it.
BBR_FAIL_TEX=1 refuses the first two, to test this on a chip that does not.
tools/patch_win.py calls apply(text) last."""

STEPS = [
    ("\tif (g_texture_problems == 1 && getenv(\"SWF_WARN_BITMAP_CAP\") != NULL)\n",
     "\tif (g_texture_problems <= 8)\n"),
    ("\tif (p->view) wgpuTextureViewRelease(p->view);\n\tif (p->tex) wgpuTextureRelease(p->tex);\n\n"
     "\tWGPUTextureDescriptor tex_desc = {0};\n",
     "\tWGPUTextureDescriptor tex_desc = {0};\n"),
    ("\ttexture_scope_push(ctx);\n\tp->tex = wgpuDeviceCreateTexture(ctx->device, &tex_desc);\n"
     "\ttexture_scope_pop(ctx, label);\n",
     "\tstatic int fail_left = -1;\n"
     "\tif (fail_left < 0) fail_left = getenv(\"BBR_FAIL_TEX\") != NULL ? 2 : 0;\n"
     "\tif (fail_left > 0 && pi >= BITMAP_STATIC_POOLS) tex_desc.size.width = 1u << 30;\n"
     "\tconst int problems = g_texture_problems;\n"
     "\ttexture_scope_push(ctx);\n\tWGPUTexture tex = wgpuDeviceCreateTexture(ctx->device, &tex_desc);\n"
     "\ttexture_scope_pop(ctx, label);\n"
     "\tif (pi >= BITMAP_STATIC_POOLS && g_texture_problems != problems)\n\t{\n"
     "\t\tif (fail_left > 0) fail_left--;\n"
     "\t\tif (g_texture_problems <= 8)\n"
     "\t\t\tfprintf(stderr, \"[render] refused: pool %u, %ux%u x %u layers, %u levels\\n\", pi, w, h, layers, levels);\n"
     "\t\tif (tex) wgpuTextureRelease(tex);\n\t\treturn 0;\n\t}\n"
     "\tif (p->view) wgpuTextureViewRelease(p->view);\n\tif (p->tex) wgpuTextureRelease(p->tex);\n"
     "\tp->tex = tex;\n"),
    ("\t                (double)w * (double)h * 4.0 * (double)layers / (1024.0 * 1024.0));\n}\n",
     "\t                (double)w * (double)h * 4.0 * (double)layers / (1024.0 * 1024.0));\n\treturn 1;\n}\n"),
    ('\t\tbitmap_pool_alloc(ctx, pi, pw, ph, want, levels, "bitmap_dynamic_pool");\n',
     '\t\tif (!bitmap_pool_alloc(ctx, pi, pw, ph, want, levels, "bitmap_dynamic_pool")\n'
     '\t\t    && (want <= p->used + 1\n'
     '\t\t        || !bitmap_pool_alloc(ctx, pi, pw, ph, p->used + 1, levels, "bitmap_dynamic_pool")))\n'
     '\t\t\treturn 0;\n'),
    # Sixteen layers of a huge picture were hundreds of MB at once (2219 x 2716 = 385 MB, refused). Start with
    # what fits in 64 MB; the pool still doubles when a frame needs more.
    ("\t\tu32 want = p->layers ? p->layers : DYNAMIC_POOL_INITIAL_LAYERS;\n",
     "\t\tu32 first = (u32) (((size_t) 64 << 20) / ((size_t) pw * ph * 4));\n"
     "\t\tif (first > DYNAMIC_POOL_INITIAL_LAYERS) first = DYNAMIC_POOL_INITIAL_LAYERS;\n"
     "\t\tif (first < 1) first = 1;\n"
     "\t\tu32 want = p->layers ? p->layers : first;\n"),
]


def apply(text):
    import re
    text, n = re.subn(r"static void (bitmap_pool_alloc\()", r"static int \1", text)
    assert n >= 1, "render_webgpu.c: no bitmap_pool_alloc"
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
