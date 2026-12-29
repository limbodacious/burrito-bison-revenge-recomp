"""The shop's selected level number lost its dark outline: the runtime drew no filter on anything inside a
filtered object, so under the button's white glow the number's own dark glow was dropped. Flash draws the inner
filter first and the outer one round the result. BBR_INNER=0 turns this off back, BBR_INNER=2 prints what
each inner filter did (first 40).
tools/patch_win.py calls apply(text) on the patched avm2_display.c and render_webgpu.c, after the other patches."""

DISPLAY = [
    ("static int g_avm2_filter_active = 0;\n",
     "static int g_avm2_filter_active = 0;\n"
     "static Avm2Object* g_avm2_filter_node;   // whose filtered picture is being drawn: its insides keep their filters\n"
     "static int avm2_inner_filters(void)\n{\n"
     "\tstatic int on = -1;\n"
     '\tif (on < 0) { const char* e = getenv("BBR_INNER"); on = e != NULL ? atoi(e) : 1; }\n'
     "\treturn on;\n}\n"),
    ("\tavm2_render_filtered_in_surface(ctx, obj, ext, parent_world, parent_alpha, parent_cx);\n"
     "\trenderer_lowq_box(outer_box);\n",
     "\tAvm2Object* const outer_node = g_avm2_filter_node;\n"
     "\tg_avm2_filter_node = obj;\n"
     "\tavm2_render_filtered_in_surface(ctx, obj, ext, parent_world, parent_alpha, parent_cx);\n"
     "\tg_avm2_filter_node = outer_node;\n"
     "\trenderer_lowq_box(outer_box);\n"),
    ("\tAvm2Cx lga_sp;\n\tfloat lga_m = 1.0f, lga_o = 0.0f;\n",
     "\tconst Avm2Cx* const plain_cx = parent_cx;\n"
     "\tconst double plain_alpha = parent_alpha;\n"
     "\tAvm2Cx lga_sp;\n\tfloat lga_m = 1.0f, lga_o = 0.0f;\n"),
    ("\tint nested_filter = renderer_begin_nested_filter(context);\n",
     "\tint nested_filter = renderer_begin_nested_filter(context);\n"
     "\tif (saved_active && avm2_inner_filters() == 2)\n\t{\n"
     "\t\tstatic int said;\n"
     '\t\tif (said++ < 40) fprintf(stderr, "[inner] %s parked=%d depth=%d layers=%d pad=%d\\n", obj == NULL ? "?" :\n'
     '\t\t\text->edittext != NULL ? "text" : "other", nested_filter, context->offscreen_depth,\n'
     "\t\t\tcontext->child_layer_open, context->filter_pad);\n\t}\n"
     "\t// Inside another filter's picture, a capture the renderer cannot set that picture aside for would wipe it.\n"
     "\tif (!nested_filter && saved_active && context->offscreen_depth > 0)\n\t{\n"
     "\t\tif (group) { parent_cx = plain_cx; parent_alpha = plain_alpha; }\n"
     "\t\tavm2_render_node(ctx, obj, parent_world, parent_alpha, parent_cx);\n"
     "\t\tg_avm2_filter_active = saved_active;\n"
     "\t\treturn;\n\t}\n"),
    # The object drawn again over its own glow: what is filtered inside it needs a capture of its own there too.
    ("\tif (draw_source_after)\n\t{\n"
     "\t\tavm2_render_node(ctx, obj, parent_world, parent_alpha, parent_cx);\n"
     "\t\trenderer_hq_filtered();",
     "\tif (draw_source_after)\n\t{\n"
     "\t\tif (nested_filter && avm2_inner_filters()) { renderer_end_nested_filter(context); nested_filter = 0; }\n"
     "\t\tavm2_render_node(ctx, obj, parent_world, parent_alpha, parent_cx);\n"
     "\t\trenderer_hq_filtered();"),
    ("\t    && ext->filter_count > 0 && g_avm2_filter_active == 0\n"
     "\t    && g_avm2_mask_capture == 0)\n",
     "\t    && ext->filter_count > 0 && g_avm2_mask_capture == 0\n"
     "\t    && (g_avm2_filter_active == 0\n"
     "\t        || (avm2_inner_filters() && g_avm2_filter_node != NULL && obj != g_avm2_filter_node\n"
     "\t            && ext->blend_mode_id <= 2)))\n"),
]

# The renderer set aside one open group at a time. When the outer filtered object is itself inside a layer,
# the inner one is the second, so the level before is remembered.
RENDER = [
    ("static int g_nested_filter_level = -1;\n",
     "static int g_nested_filter_level = -1;\n"
     "static int g_nested_prev[CHILD_LAYER_MAX];   // the level set aside before this one\n"),
    ("ctx->render_pass == NULL || g_nested_filter_level >= 0) return 0;\n\tint level = ctx->child_layer_open;\n",
     "ctx->render_pass == NULL) return 0;\n\tint level = ctx->child_layer_open;\n"),
    ("\tg_nested_filter_level = level;\n\tif (level > 0) g_mark_other",
     "\tg_nested_prev[level] = g_nested_filter_level;\n\tg_nested_filter_level = level;\n\tif (level > 0) g_mark_other"),
    ("\tint level = g_nested_filter_level;\n\tg_nested_filter_level = -1;\n",
     "\tint level = g_nested_filter_level;\n\tg_nested_filter_level = g_nested_prev[level];\n"),
]


def apply(text):
    if "static int g_avm2_filter_active = 0;\n" in text:
        name, steps = "avm2_display.c", DISPLAY
    else:
        name, steps = "render_webgpu.c", RENDER
    for old, new in steps:
        n = text.count(old)
        assert n == 1, f"{name}: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
