"""The graphics driver reset on an Intel integrated chip: a try at it, NOT a proven fix (the cause is not found).
Before every render pass with a depth or stencil attachment, a compute step that does nothing is
encoded. It is meant to make the driver switch its pipeline to compute and back, flushing in between.
Runs on render_webgpu.c after patch_scramble.apply (it needs g_hand_dev from patch_win's HAND steps).

BBR_FREEZE=0 turns it off."""

STEPS = [
    # the ring of filter settings: a wrap inside one frame overwrites draws not yet run
    ("#define FILTER_UNIFORM_SLOTS  1024u  // 256 KB", "#define FILTER_UNIFORM_SLOTS  8192u  // 2 MB"),
    ("\tconst int passes = 2 * (int) quality;\n",
     "\tif (quality > 15) quality = 15;   // Flash Player's own limit\n\tconst int passes = 2 * (int) quality;\n"),
    ("static TapeOp* tape_add(u32 op, u32 i)\n",
     "static void bbr_freeze_step(WGPUCommandEncoder e, const WGPURenderPassDescriptor* d);   // at the end of this file\n"
     "void win_recover_pass(const char*);\n"
     "static TapeOp* tape_add(u32 op, u32 i)\n"),
    # the two places a pass is really begun: at once, or when the tape is played
    ("\tif (e != TAPE_ENC) return wgpuCommandEncoderBeginRenderPass(e, d);\n",
     "\tif (e != TAPE_ENC) { bbr_freeze_step(e, d); win_recover_pass(d->label.data); return wgpuCommandEncoderBeginRenderPass(e, d); }\n"),
    ("\t\t\tif (e != NULL) p = wgpuCommandEncoderBeginRenderPass(e, &s->d);\n",
     "\t\t\tif (e != NULL) { bbr_freeze_step(e, &s->d); win_recover_pass(s->d.label.data); p = wgpuCommandEncoderBeginRenderPass(e, &s->d); }\n"),
]

END = r"""
// --- The graphics driver reset (tools/patch_freeze.py) ---
static void bbr_freeze_step(WGPUCommandEncoder e, const WGPURenderPassDescriptor* d)
{
	static int on = -1;
	static WGPUDevice made_for;
	static WGPUComputePipeline nothing;
	if (on < 0) { const char* v = getenv("BBR_FREEZE"); on = v == NULL || atoi(v) != 0; }
	if (!on || d->depthStencilAttachment == NULL || g_hand_dev == NULL) return;
	if (made_for != g_hand_dev)
	{
		WGPUShaderModule m = create_shader(g_hand_dev, "@compute @workgroup_size(1) fn cs() {}\n", "bbr_freeze");
		if (m == NULL) return;
		if (nothing != NULL) wgpuComputePipelineRelease(nothing);
		WGPUComputePipelineDescriptor pd = {0};
		pd.compute.module = m;
		pd.compute.entryPoint = WGPU_LABEL("cs");
		nothing = wgpuDeviceCreateComputePipeline(g_hand_dev, &pd);
		wgpuShaderModuleRelease(m);
		made_for = g_hand_dev;
		fprintf(stderr, "graphics: a compute step before each stencil pass (BBR_FREEZE=0 turns it off)\n");
	}
	if (nothing == NULL) return;
	WGPUComputePassEncoder c = wgpuCommandEncoderBeginComputePass(e, NULL);
	if (c == NULL) return;
	wgpuComputePassEncoderSetPipeline(c, nothing);
	wgpuComputePassEncoderDispatchWorkgroups(c, 1, 1, 1);
	wgpuComputePassEncoderEnd(c);
	wgpuComputePassEncoderRelease(c);
}
"""


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text + END
