// Plays [from, to) into e and lets go of what it held. e = NULL: only lets go. The detector's own version (tools/make_trace.py):
// each step is sent on its own; BBR_CRUMB_ONE=1 sends each single draw on its own; BBR_SKIP_STEP / BBR_SKIP_NAME leave steps out.
static int crumb_skip(const char* label, u32 k, u32 to)
{
	static const char *step, *name; static int read;
	if (!read) { read = 1; step = getenv("BBR_SKIP_STEP"); name = getenv("BBR_SKIP_NAME"); }
	if (step != NULL && !strncmp(label, step, strlen(step))) return 1;
	if (name != NULL) for (; k < to && g_tape.op[k].op != TAPE_END; k++) if (g_tape.op[k].op == TAPE_NOTE)
	{ CrumbNote c; memcpy(&c, g_tape.op[k].f, sizeof(c)); if (c.name != NULL && !strcmp(c.name, name)) return 1; }
	return 0;
}
static WGPUCommandEncoder tape_play(WGPUCommandEncoder e, u32 from, u32 to)
{
	static int one_on = -1; if (one_on < 0) one_on = hand_env("BBR_CRUMB_ONE");
	WGPURenderPassEncoder p = NULL; const char* label = "?"; u32 w = 0, h = 0, nth = 0; TapePass* s = NULL;
	const TapeOp *pipe = NULL, *ref = NULL, *vbuf = NULL, *sci = NULL, *port = NULL, *group[8] = { NULL };
	#define CRUMB_SEND(what) do { WGPUCommandBuffer cb = wgpuCommandEncoderFinish(e, NULL); wgpuCommandEncoderRelease(e); \
		crumb_pass(crumb_ctx->device, crumb_ctx->queue, cb, what, w, h); wgpuCommandBufferRelease(cb); e = wgpuDeviceCreateCommandEncoder(crumb_ctx->device, NULL); } while (0)
	#define CRUMB_SET(o) switch ((o)->op) { \
		case TAPE_PIPE: wgpuRenderPassEncoderSetPipeline(p, (WGPURenderPipeline) (o)->obj); break; \
		case TAPE_REF: wgpuRenderPassEncoderSetStencilReference(p, (o)->i); break; \
		case TAPE_GROUP: wgpuRenderPassEncoderSetBindGroup(p, (o)->i, (WGPUBindGroup) (o)->obj, 0, NULL); break; \
		case TAPE_VBUF: wgpuRenderPassEncoderSetVertexBuffer(p, 0, (WGPUBuffer) (o)->obj, 0, WGPU_WHOLE_SIZE); break; \
		case TAPE_SCISSOR: wgpuRenderPassEncoderSetScissorRect(p, (o)->u[0], (o)->u[1], (o)->u[2], (o)->u[3]); break; \
		case TAPE_PORT: wgpuRenderPassEncoderSetViewport(p, (o)->f[0], (o)->f[1], (o)->f[2], (o)->f[3], (o)->f[4], (o)->f[5]); break; }
	for (u32 k = from; e != NULL && k < to; k++)
	{
		const TapeOp* o = &g_tape.op[k];
		switch (o->op)
		{
		case TAPE_BEGIN:
			s = &g_tape.pass[o->i]; s->d.colorAttachments = s->c; label = s->d.label.data != NULL ? s->d.label.data : "no name"; w = h = nth = 0;
			if (s->d.depthStencilAttachment != NULL) s->d.depthStencilAttachment = &s->z;
			pipe = ref = vbuf = sci = port = NULL; memset(group, 0, sizeof(group));
			if (crumb_on > 0 && crumb_skip(label, k, to)) break;
			bbr_freeze_step(e, &s->d); win_recover_pass(s->d.label.data);
			if (one_on) { for (size_t i = 0; i < s->d.colorAttachmentCount; i++) s->c[i].storeOp = WGPUStoreOp_Store;
				if (s->d.depthStencilAttachment != NULL && s->z.stencilStoreOp != WGPUStoreOp_Undefined) s->z.stencilStoreOp = WGPUStoreOp_Store;
				if (s->d.depthStencilAttachment != NULL && s->z.depthStoreOp != WGPUStoreOp_Undefined) s->z.depthStoreOp = WGPUStoreOp_Store; }
			p = wgpuCommandEncoderBeginRenderPass(e, &s->d);
			break;
		case TAPE_END:
			if (p == NULL) break;
			wgpuRenderPassEncoderEnd(p); wgpuRenderPassEncoderRelease(p); p = NULL;
			if (crumb_on > 0) CRUMB_SEND(label);
			break;
		case TAPE_NOTE: if (p != NULL) { CrumbNote c; memcpy(&c, o->f, sizeof(c)); crumb_list(&c, o->i); } break;
		case TAPE_PIPE: pipe = o; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_REF: ref = o; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_GROUP: if (o->i < 8) group[o->i] = o; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_VBUF: vbuf = o; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_SCISSOR: sci = o; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_PORT: port = o; w = (u32) o->f[2]; h = (u32) o->f[3]; if (p != NULL) CRUMB_SET(o); break;
		case TAPE_DRAW:
			if (p == NULL) break;
			wgpuRenderPassEncoderDraw(p, o->u[0], o->u[1], o->u[2], o->u[3]);
			if (one_on && crumb_on > 0)   // this one draw on its own; the next goes on in the same picture
			{
				wgpuRenderPassEncoderEnd(p); wgpuRenderPassEncoderRelease(p); nth++;
				CRUMB_SEND(label);
				for (size_t i = 0; i < s->d.colorAttachmentCount; i++) s->c[i].loadOp = WGPULoadOp_Load;
				if (s->d.depthStencilAttachment != NULL && s->z.stencilLoadOp != WGPULoadOp_Undefined) s->z.stencilLoadOp = WGPULoadOp_Load;
				if (s->d.depthStencilAttachment != NULL && s->z.depthLoadOp != WGPULoadOp_Undefined) s->z.depthLoadOp = WGPULoadOp_Load;
				p = wgpuCommandEncoderBeginRenderPass(e, &s->d);
				const TapeOp* again[] = { pipe, ref, vbuf, sci, port };
				for (int i = 0; i < 5; i++) if (again[i] != NULL) CRUMB_SET(again[i]);
				for (int i = 0; i < 8; i++) if (group[i] != NULL) CRUMB_SET(group[i]);
			}
			break;
		case TAPE_COPY: { const TapeCopy* c = &g_tape.copy[o->i]; wgpuCommandEncoderCopyTextureToTexture(e, &c->from, &c->to, &c->size); break; }
		}
	}
	for (u32 k = from; k < to; k++)   // now let go of everything
	{
		const TapeOp* o = &g_tape.op[k];
		if (o->op == TAPE_BEGIN)
		{
			TapePass* t = &g_tape.pass[o->i];
			for (size_t i = 0; i < t->d.colorAttachmentCount; i++) { if (t->c[i].view != NULL) wgpuTextureViewRelease(t->c[i].view); if (t->c[i].resolveTarget != NULL) wgpuTextureViewRelease(t->c[i].resolveTarget); }
			if (t->d.depthStencilAttachment != NULL) wgpuTextureViewRelease(t->z.view);
		}
		else if (o->op == TAPE_PIPE) wgpuRenderPipelineRelease((WGPURenderPipeline) o->obj);
		else if (o->op == TAPE_GROUP) wgpuBindGroupRelease((WGPUBindGroup) o->obj);
		else if (o->op == TAPE_VBUF) wgpuBufferRelease((WGPUBuffer) o->obj);
		else if (o->op == TAPE_COPY) { const TapeCopy* c = &g_tape.copy[o->i]; wgpuTextureRelease(c->from.texture); wgpuTextureRelease(c->to.texture); }
	}
	return e;
}
