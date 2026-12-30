"""BBR_TIME=1: how long the graphics chip takes for each kind of drawing step. Every 40th picture is measured with
timestamps in every render pass (after every draw where the backend can) and the sums are printed every 5 measured
pictures: milliseconds a picture, draws, corners, pass, and the line of render_webgpu.c that made the pipeline.
Off, nothing is asked of the driver and nothing is drawn differently. Runs last of all on render_webgpu.c."""

HEAD = r'''// tools/patch_time.py
#include <webgpu/wgpu.h>
#define BBR_TIME_MAX 4000
typedef struct { const char* pass; WGPURenderPipeline pipe; u32 prev, n; } BbrStamp;
static struct
{
	int on, inside, live, frame, shots;
	WGPUDevice dev; WGPUQuerySet set; WGPUBuffer out, map;
	u32 n; BbrStamp at[BBR_TIME_MAX];
	struct { WGPURenderPassEncoder p; WGPURenderPipeline pipe; const char* pass; u32 prev; } open[8];
	u32 open_n, pipes; struct { WGPURenderPipeline p; const char* name; int line; } pipe[256];
	u32 sums; struct { const char* pass; WGPURenderPipeline pipe; double ms; u32 draws; uint64_t corners; } sum[256];
	double total;
} g_time;

static WGPURenderPipeline bbr_time_pipe(int line, const char* name, WGPURenderPipeline p)
{
	if (p != NULL && g_time.pipes < 256) { g_time.pipe[g_time.pipes].p = p; g_time.pipe[g_time.pipes].name = name; g_time.pipe[g_time.pipes++].line = line; }
	return p;
}

static WGPURenderPassEncoder bbr_time_begin(WGPUCommandEncoder e, const WGPURenderPassDescriptor* d)
{
	if (!g_time.live || g_time.n + 2 > BBR_TIME_MAX) return wgpuCommandEncoderBeginRenderPass(e, d);
	WGPURenderPassDescriptor t = *d;
	WGPUPassTimestampWrites w = {0};
	w.querySet = g_time.set; w.beginningOfPassWriteIndex = g_time.n; w.endOfPassWriteIndex = g_time.n + 1;
	t.timestampWrites = &w;
	WGPURenderPassEncoder p = wgpuCommandEncoderBeginRenderPass(e, &t);
	const u32 o = g_time.open_n++ % 8;
	g_time.open[o].p = p; g_time.open[o].pipe = NULL; g_time.open[o].pass = d->label.data ? d->label.data : "?"; g_time.open[o].prev = g_time.n;
	g_time.at[g_time.n] = (BbrStamp) { g_time.open[o].pass, NULL, ~0u, 0 };
	// without a time after each draw the whole pass is one step
	g_time.at[g_time.n + 1] = (BbrStamp) { g_time.open[o].pass, NULL, g_time.inside ? ~0u : g_time.n, 0 };
	g_time.n += 2;
	return p;
}

static int bbr_time_open(WGPURenderPassEncoder p)
{
	for (u32 k = 0; k < 8 && k < g_time.open_n; k++) { const int o = (int) ((g_time.open_n - 1 - k) % 8); if (g_time.open[o].p == p) return o; }
	return -1;
}
static void bbr_time_set(WGPURenderPassEncoder p, WGPURenderPipeline x)
{
	const int o = g_time.live ? bbr_time_open(p) : -1;
	if (o >= 0) g_time.open[o].pipe = x;
}
static void bbr_time_draw(WGPURenderPassEncoder p, u32 corners)
{
	const int o = g_time.live && g_time.inside && g_time.n < BBR_TIME_MAX ? bbr_time_open(p) : -1;
	if (o < 0) return;
	wgpuRenderPassEncoderWriteTimestamp(p, g_time.set, g_time.n);
	g_time.at[g_time.n] = (BbrStamp) { g_time.open[o].pass, g_time.open[o].pipe, g_time.open[o].prev, corners };
	g_time.open[o].prev = g_time.n++;
}

'''

TAIL = r'''
// --- How long the chip takes (tools/patch_time.py) ---
static void bbr_time_mapped(WGPUMapAsyncStatus s, WGPUStringView m, void* a, void* b) { (void) m; (void) b; *(int*) a = s == WGPUMapAsyncStatus_Success ? 1 : -1; }

static void bbr_time_features(WebGPURenderContext* ctx, WGPUDeviceDescriptor* d)
{
	const char* e = getenv("BBR_TIME");
	static WGPUFeatureName want[3];
	if (e == NULL || atoi(e) == 0) return;
	size_t n = 0;
	if (!wgpuAdapterHasFeature(ctx->adapter, WGPUFeatureName_TimestampQuery)) { fprintf(stderr, "time: this backend has no chip timer\n"); return; }
	want[n++] = WGPUFeatureName_TimestampQuery;
	if (atoi(e) != 2 && wgpuAdapterHasFeature(ctx->adapter, (WGPUFeatureName) WGPUNativeFeature_TimestampQueryInsidePasses)
	    && wgpuAdapterHasFeature(ctx->adapter, (WGPUFeatureName) WGPUNativeFeature_TimestampQueryInsideEncoders))
	{
		want[n++] = (WGPUFeatureName) WGPUNativeFeature_TimestampQueryInsideEncoders;
		want[n++] = (WGPUFeatureName) WGPUNativeFeature_TimestampQueryInsidePasses;
		g_time.inside = 1;
	}
	d->requiredFeatures = want; d->requiredFeatureCount = n;
	g_time.on = 1;
	fprintf(stderr, "time: on, %s\n", g_time.inside ? "after every draw" : "whole passes only");
}

static void bbr_time_report(void)
{
	fprintf(stderr, "time: %.1f ms a picture, %d pictures\n", g_time.total / g_time.shots, g_time.shots);
	for (int k = 0; k < 24; k++)
	{
		int top = -1;
		for (u32 i = 0; i < g_time.sums; i++) if (g_time.sum[i].ms > 0 && (top < 0 || g_time.sum[i].ms > g_time.sum[top].ms)) top = (int) i;
		if (top < 0) break;
		const char* name = ""; int line = 0;
		for (u32 i = 0; i < g_time.pipes; i++) if (g_time.pipe[i].p == g_time.sum[top].pipe) { name = g_time.pipe[i].name; line = g_time.pipe[i].line; }
		fprintf(stderr, "time:  %7.2f ms  %5.0f draws  %8.0f corners  %s | %s @%d\n", g_time.sum[top].ms / g_time.shots,
		        (double) g_time.sum[top].draws / g_time.shots, (double) g_time.sum[top].corners / g_time.shots,
		        g_time.sum[top].pass, name ? name : "?", line);
		g_time.sum[top].ms = 0;
	}
	g_time.sums = 0; g_time.shots = 0; g_time.total = 0;
}

static void bbr_time_frame(WebGPURenderContext* ctx)   // after the last submit of a picture
{
	if (!g_time.on) return;
	if (g_time.live && g_time.n != 0)
	{
		const uint64_t size = (uint64_t) g_time.n * 8;
		WGPUCommandEncoder e = wgpuDeviceCreateCommandEncoder(ctx->device, NULL);
		wgpuCommandEncoderResolveQuerySet(e, g_time.set, 0, g_time.n, g_time.out, 0);
		wgpuCommandEncoderCopyBufferToBuffer(e, g_time.out, 0, g_time.map, 0, size);
		WGPUCommandBuffer c = wgpuCommandEncoderFinish(e, NULL);
		wgpuCommandEncoderRelease(e);
		wgpuQueueSubmit(ctx->queue, 1, &c);
		wgpuCommandBufferRelease(c);
		int done = 0;
		WGPUBufferMapCallbackInfo cb = {0};
		cb.mode = WGPUCallbackMode_AllowSpontaneous; cb.callback = bbr_time_mapped; cb.userdata1 = &done;
		wgpuBufferMapAsync(g_time.map, WGPUMapMode_Read, 0, size, cb);
		for (int i = 0; i < 100 && done == 0; i++) wgpuDevicePoll(ctx->device, 1, NULL);
		const uint64_t* t = done == 1 ? (const uint64_t*) wgpuBufferGetConstMappedRange(g_time.map, 0, size) : NULL;
		if (t != NULL)
		{
			const double ms = wgpuQueueGetTimestampPeriod(ctx->queue) / 1e6;
			uint64_t from = ~0ull, to = 0;
			double gaps = 0, draws = 0;
			char big[1024] = "";
			size_t big_n = 0;
			for (u32 i = 0; i < g_time.n; i++)
			{
				if (t[i] < from) from = t[i];
				if (t[i] > to) to = t[i];
				const BbrStamp* s = &g_time.at[i];
				if (i > 0 && t[i] > t[i - 1])
				{
					const double d = (double) (t[i] - t[i - 1]) * ms;
					if (s->prev == ~0u) gaps += d; else draws += d;
					if (d > 1.0 && big_n < 700) big_n += (size_t) snprintf(big + big_n, sizeof(big) - big_n, " %.1f %s%s%s", d, s->prev == ~0u ? g_time.at[i - 1].pass : "", s->prev == ~0u ? ">" : "", s->pass);
				}
				if (s->prev == ~0u || t[i] < t[s->prev]) continue;
				u32 k = 0;
				while (k < g_time.sums && (g_time.sum[k].pipe != s->pipe || strcmp(g_time.sum[k].pass, s->pass) != 0)) k++;
				if (k == 256) continue;
				if (k == g_time.sums) { memset(&g_time.sum[k], 0, sizeof(g_time.sum[k])); g_time.sum[k].pass = s->pass; g_time.sum[k].pipe = s->pipe; g_time.sums++; }
				g_time.sum[k].ms += (double) (t[i] - t[s->prev]) * ms; g_time.sum[k].draws++; g_time.sum[k].corners += s->n;
			}
			g_time.total += (double) (to - from) * ms;
			fprintf(stderr, "time: one picture %.1f ms, %u steps: between passes %.1f, drawing %.1f. Big:%s\n", (double) (to - from) * ms, g_time.n, gaps, draws, big);
			g_time.shots++;
		}
		else fprintf(stderr, "time: the times could not be read\n");
		wgpuBufferUnmap(g_time.map);
		if (g_time.shots >= 5) bbr_time_report();
	}
	g_time.live = ++g_time.frame % 40 == 0;
	g_time.n = g_time.open_n = 0;
	if (g_time.live && g_time.dev != ctx->device)
	{
		WGPUQuerySetDescriptor q = {0};
		q.type = WGPUQueryType_Timestamp; q.count = BBR_TIME_MAX;
		g_time.set = wgpuDeviceCreateQuerySet(ctx->device, &q);
		WGPUBufferDescriptor b = {0};
		b.size = BBR_TIME_MAX * 8; b.usage = WGPUBufferUsage_QueryResolve | WGPUBufferUsage_CopySrc;
		g_time.out = wgpuDeviceCreateBuffer(ctx->device, &b);
		b.usage = WGPUBufferUsage_MapRead | WGPUBufferUsage_CopyDst;
		g_time.map = wgpuDeviceCreateBuffer(ctx->device, &b);
		g_time.dev = ctx->device;
	}
}
'''

STEPS = [
    ("static TapeOp* tape_add(u32 op, u32 i)\n", HEAD + "static TapeOp* tape_add(u32 op, u32 i)\n"),
    ("win_recover_pass(d->label.data); return wgpuCommandEncoderBeginRenderPass(e, d); }", "win_recover_pass(d->label.data); return bbr_time_begin(e, d); }"),
    ("p = wgpuCommandEncoderBeginRenderPass(e, &s->d); }", "p = bbr_time_begin(e, &s->d); }"),
    ("\tif (p != TAPE_PASS) { wgpuRenderPassEncoderSetPipeline(p, x); return; }", "\tif (p != TAPE_PASS) { bbr_time_set(p, x); wgpuRenderPassEncoderSetPipeline(p, x); return; }"),
    ("else if (op == TAPE_DRAW) wgpuRenderPassEncoderDraw(p, a, b, c, d);", "else if (op == TAPE_DRAW) { wgpuRenderPassEncoderDraw(p, a, b, c, d); bbr_time_draw(p, a); }"),
    ("case TAPE_PIPE: if (p != NULL) wgpuRenderPassEncoderSetPipeline(p, (WGPURenderPipeline) o->obj);",
     "case TAPE_PIPE: if (p != NULL) { bbr_time_set(p, (WGPURenderPipeline) o->obj); wgpuRenderPassEncoderSetPipeline(p, (WGPURenderPipeline) o->obj); }"),
    ("case TAPE_DRAW: if (p != NULL) wgpuRenderPassEncoderDraw(p, o->u[0], o->u[1], o->u[2], o->u[3]); break;",
     "case TAPE_DRAW: if (p != NULL) { wgpuRenderPassEncoderDraw(p, o->u[0], o->u[1], o->u[2], o->u[3]); bbr_time_draw(p, o->u[0]); } break;"),
    ("#define wgpuDeviceCreateRenderPipeline(d, p) (win_load_step(), wgpuDeviceCreateRenderPipeline(d, p))",
     "#define wgpuDeviceCreateRenderPipeline(d, p) (win_load_step(), bbr_time_pipe(__LINE__, (p)->label.data, wgpuDeviceCreateRenderPipeline(d, p)))"),
    ("static void on_device_ready(WGPURequestDeviceStatus status,",
     "static void bbr_time_features(WebGPURenderContext* ctx, WGPUDeviceDescriptor* d);   // at the end of this file\n"
     "static void bbr_time_frame(WebGPURenderContext* ctx);\n"
     "static void on_device_ready(WGPURequestDeviceStatus status,"),
    ("\tif (!g_win_no_present) bbr_scramble_wait(ctx);", "\tbbr_time_frame(ctx);\n\tif (!g_win_no_present) bbr_scramble_wait(ctx);"),
    ("\t\trequest_device_sync(ctx, &dev_desc);\n", "\t\tbbr_time_features(ctx, &dev_desc);\n\t\trequest_device_sync(ctx, &dev_desc);\n"),
]


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"patch_time: {n} of {old[:70]!r}"
        text = text.replace(old, new)
    return text + TAIL
