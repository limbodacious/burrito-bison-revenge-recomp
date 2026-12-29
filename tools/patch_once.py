"""A glow inside a layer (the shop's texts) closed the layer's pass and opened the very same one again after
putting the glow down: a full-window load and store of colour and stencil, for nothing. The pass now stays open,
in the state a new one starts with. BBR_ONCE=0 turns this off.
tools/patch_win.py calls apply(text) last, after its HAND list."""

STEPS = [
    ("static WGPURenderPassEncoder rp_begin(WGPUCommandEncoder* at, const WGPURenderPassDescriptor* d)\n{\n",
     "static unsigned g_pass_count, g_group_pass;   // passes begun; the number of the last one begin_group_pass_on began\n"
     "static WGPURenderPassEncoder rp_begin(WGPUCommandEncoder* at, const WGPURenderPassDescriptor* d)\n{\n"
     "\tg_pass_count++;\n"),
    ('\trp_desc.label = WGPU_LABEL("nested_filter_group_resume");\n\trp_desc.colorAttachmentCount = 1;\n'
     "\trp_desc.colorAttachments = &color_att;\n\trp_desc.depthStencilAttachment = &ds_att;\n"
     "\tctx->render_pass = wgpuCommandEncoderBeginRenderPass(ctx->encoder, &rp_desc);\n",
     '\trp_desc.label = WGPU_LABEL("nested_filter_group_resume");\n\trp_desc.colorAttachmentCount = 1;\n'
     "\trp_desc.colorAttachments = &color_att;\n\trp_desc.depthStencilAttachment = &ds_att;\n"
     "\tctx->render_pass = wgpuCommandEncoderBeginRenderPass(ctx->encoder, &rp_desc);\n"
     "\tg_group_pass = g_pass_count;\n"),
    ("\tint level = g_nested_filter_level;\n\tg_nested_filter_level = -1;\n\tif (ctx->render_pass)\n\t{\n",
     "\tint level = g_nested_filter_level;\n\tg_nested_filter_level = -1;\n"
     "\tstatic int once = -1;\n"
     '\tif (once < 0) once = !(getenv("BBR_ONCE") != NULL && atoi(getenv("BBR_ONCE")) == 0);\n'
     "\tint same = once && ctx->render_pass != NULL && g_group_pass == g_pass_count && ctx->filter_pad == 0\n"
     "\t           && g_pass_view == ctx->child_layers[level].view && g_pass_msaa == ctx->child_layers[level].msaa_view\n"
     "\t           && g_pass_ds == ctx->child_layers[level].ds_view;\n"
     "#if SCN\n\tif (scn_on()) same = 0;\n#endif\n"
     "#if HQM\n\tif (hqm_collecting) same = 0;\n#endif\n"
     "\tif (same)\n\t{\n"
     "\t\tchild_layer_swap(ctx, level);\n"
     "\t\tnested_b_swap(ctx, level);\n"
     "\t\tctx->child_layer_open = level;\n"
     "\t\trp_on(ctx->render_pass);\n"
     "\t\tif (g_rp.sc_on) filter_ext_unscissor(ctx);\n"
     "\t\twgpuRenderPassEncoderSetStencilReference(ctx->render_pass, 0);\n"
     "\t\trestore_draw_pipeline(ctx);\n"
     "\t\twgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 0, ctx->vertex_storage_bg, 0, NULL);\n"
     "\t\twgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 2, ctx->fragment_sampler_bg, 0, NULL);\n"
     "\t\tHQM_BIND_NONE(ctx);\n"
     "\t\twgpuRenderPassEncoderSetBindGroup(ctx->render_pass, 1, ctx->vertex_uniform_bg, 0, NULL);\n"
     "\t\treturn;\n\t}\n"
     "\tif (ctx->render_pass)\n\t{\n"),
]


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
