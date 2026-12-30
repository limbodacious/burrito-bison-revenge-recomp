// Names what the graphics chip was drawing when it stopped. Only in the test program tools/make_trace.py builds.
// A frame is sent in pieces; each piece remembers which game objects are in it, and the chip reports each one done.
// The oldest piece not reported done is the one it is stuck on. Written to the log 600 ms into a hang: Windows resets at 2 s.
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <webgpu/webgpu.h>
#include <webgpu/wgpu.h>
#define PIECES 4096
#define PARTS 40
#define STUCK_MS 600
typedef struct { const char *name, *pipe; int bg; unsigned draws, corners; } Part;
typedef struct { volatile unsigned id; unsigned frame, nth, draws, corners, tex_kb; const char* what; int n; double sent; volatile double done; int told; Part part[PARTS]; } Piece;
static Piece ring[PIECES]; static volatile unsigned next_id = 1;
static struct { int n; unsigned draws, corners; Part part[PARTS]; } now_[2];   // 0 the picture itself, 1 glow layers
static struct { void* p; const char* name; } pipes[256]; static int pipe_n;
static WGPUDevice dev; static volatile double polled; static volatile int lost;
static unsigned frame, nth, tex_kb;
int crumb_on = -1, crumb_bg, crumb_nobg, crumb_onlybg, crumb_force; static int waits, corners_max, draws_max, test_at, test_glow;
static const char* name_ = "the game"; static struct { const char* name; int bg; } stack[256]; static int depth;
static volatile unsigned bg_draws, bg_frames, bg_met, bg_corners; static unsigned bg_was;   // is the scenery drawn at all, and how much
static double cost[3], cost_top[3]; static unsigned cost_frames, cost_n[3];

static double ms(void) { static double f; LARGE_INTEGER t; if (!f) { QueryPerformanceFrequency(&t); f = 1000.0 / t.QuadPart; } QueryPerformanceCounter(&t); return t.QuadPart * f; }
static int num(const char* k) { const char* e = getenv(k); return e ? atoi(e) : 0; }

static void tell(const Piece* p, const char* head)
{
	fprintf(stderr, "%s piece %u of frame %u, %s: %u draws, %u corners, %u KB of pictures sent up before it\n", head, p->nth, p->frame, p->what, p->draws, p->corners, p->tex_kb);
	for (int i = 0; i < p->n; i++)
		fprintf(stderr, "[stuck]     %s%s, step %s: %u draws, %u corners\n", p->part[i].bg ? "BACKGROUND " : "", p->part[i].name, p->part[i].pipe, p->part[i].draws, p->part[i].corners);
}
static DWORD WINAPI poller(void* u)   // apart from the writer: this call can get stuck with the chip
{
	(void) u;
	for (;;) { Sleep(20); if (dev && !lost) { wgpuDevicePoll(dev, 0, NULL); polled = ms(); } }
}
static DWORD WINAPI writer(void* u)
{
	(void) u; double alive = ms(); unsigned tells = 0, frame_was = 0;
	for (;;)
	{
		Sleep(50);
		const unsigned end = next_id; const double t = ms(); double before = 0;
		for (unsigned id = end > PIECES ? end - PIECES + 8 : 1; id < end; id++)
		{
			Piece* p = &ring[id % PIECES];
			if (p->id != id) continue;
			if (p->done) { before = p->done; if (p->told == 1) { p->told = 2; fprintf(stderr, "[stuck] piece %u of frame %u finished after all, %.0f ms after it was sent\n", p->nth, p->frame, p->done - p->sent); fflush(stderr); } continue; }
			const double from = p->sent > before ? p->sent : before;
			if (t - from < STUCK_MS || p->told || tells > 200) break;
			p->told = 1; tells++;
			fprintf(stderr, "[stuck] ==== the chip has been on one piece for %.0f ms (it last answered %.0f ms ago; %u pieces wait behind it)\n", t - from, t - polled, end - 1 - id);
			tell(p, "[stuck] STUCK ON");
			for (unsigned b = id - 1; b + 9 > id && b; b--) { const Piece* q = &ring[b % PIECES]; if (q->id == b) { fprintf(stderr, "[stuck] finished before it (%.0f ms):", q->done - q->sent); tell(q, ""); } }
			for (unsigned b = id + 1; b < end && b < id + 3; b++) tell(&ring[b % PIECES], "[stuck] waiting behind it:");
			fflush(stderr);
			break;
		}
		if (t - alive > 10000) { alive = t; fprintf(stderr, "[piece] frame %u, %u pieces so far, chip answered %.0f ms ago; since the last line %u pictures, background in %u of them, %u draws, %u corners, %u objects met\n", frame, end - 1, t - polled, frame - frame_was, bg_frames, bg_draws, bg_corners, bg_met);
			const Piece* q = &ring[(end - 1) % PIECES]; if (end > 1) { fprintf(stderr, "[names]"); for (int i = 0; i < q->n; i++) fprintf(stderr, " %s%s:%s", q->part[i].bg ? "*" : "", q->part[i].name, q->part[i].pipe); fprintf(stderr, "\n"); }
			frame_was = frame; bg_frames = bg_draws = bg_corners = bg_met = 0; fflush(stderr); }
	}
}
int crumb_noletters(void) { static int off = -1; if (off < 0) { off = num("BBR_NOLETTERS"); fprintf(stderr, "[piece] letters %s\n", off ? "OFF" : "on"); } return off; }
int crumb_masks(void) { static int on = -1; if (on < 0) { on = !num("BBR_NOSTENCIL"); fprintf(stderr, "[piece] masks %s\n", on ? "on" : "OFF"); } return on; }
int crumb_start(void)
{
	if (crumb_on >= 0) return crumb_on;
	crumb_on = num("BBR_CRUMB"); crumb_nobg = num("BBR_NOBG"); crumb_onlybg = num("BBR_ONLYBG"); waits = num("BBR_CRUMB_WAIT"); test_at = num("BBR_CRUMB_TEST");
	corners_max = num("BBR_CRUMB_CORNERS"); if (!corners_max) corners_max = 12000; draws_max = num("BBR_CRUMB_DRAWS"); if (!draws_max) draws_max = 24; test_glow = num("BBR_CRUMB_TESTGLOW");
	if (getenv("BBR_CHIPPRIO") != NULL)   // the game's own place in line for the chip: 2 normal, 3 above normal, 4 high
	{
		LONG (WINAPI *pri)(HANDLE, int) = (void*) GetProcAddress(LoadLibraryA("gdi32.dll"), "D3DKMTSetProcessSchedulingPriorityClass");
		fprintf(stderr, "[piece] chip priority %d: answer %lx\n", num("BBR_CHIPPRIO"), pri != NULL ? pri(GetCurrentProcess(), num("BBR_CHIPPRIO")) : -1L);
	}
	if (crumb_on) { CreateThread(NULL, 0, writer, NULL, 0, NULL); if (!waits) CreateThread(NULL, 0, poller, NULL, 0, NULL); }
	fprintf(stderr, "[piece] naming %d, background %s, wait %d\n", crumb_on, crumb_nobg ? "OFF" : crumb_onlybg ? "ONLY" : "on", waits);
	return crumb_on;
}
// --- where in the game's own list of objects the drawing is
static const char* keep_name(const char* s, unsigned n)
{
	static struct { const char* from; char* own; } seen[4096];
	unsigned h = (unsigned) (((uintptr_t) s >> 3) * 2654435761u) >> 20;
	for (unsigned i = 0; i < 4096; i++, h = (h + 1) & 4095)
	{
		if (seen[h].from == s) return seen[h].own;
		if (seen[h].from == NULL) { char* o = malloc(n + 1); memcpy(o, s, n); o[n] = 0; seen[h].from = s; return seen[h].own = o; }
	}
	return "?";
}
static int plain(const char* n)
{
	static const char* const list[] = { "Shape", "MovieClip", "Sprite", "Bitmap", "TextField", "StaticText", "MorphShape", "Avatar", "SimpleButton", "Loader", "Stage", "Video" };
	for (unsigned i = 0; i < sizeof(list) / sizeof(*list); i++) if (!strcmp(n, list[i])) return 1;
	return 0;
}
int crumb_enter(const char* s, unsigned n)   // 1: leave this object out. Always followed by crumb_leave
{
	crumb_start();
	if (depth < 256) { stack[depth].name = name_; stack[depth].bg = crumb_bg; }
	depth++;
	if (s == NULL || !n) return 0;
	const char* k = keep_name(s, n);
	if (!plain(k)) name_ = k;
	if (!crumb_bg && !strncmp(k, "parallax", 8)) { bg_met++; crumb_bg = 1; crumb_force = 1; return crumb_nobg; }   // the game's classes for its scenery
	return 0;
}
void crumb_leave(void)
{
	if (--depth < 256) { if (crumb_bg && !stack[depth].bg) crumb_force = 1; name_ = stack[depth].name; crumb_bg = stack[depth].bg; }
}
int crumb_left_out(void) { return crumb_onlybg && !crumb_bg; }
// --- what the renderer tells
void crumb_pipe(void* p, const char* name) { if (pipe_n < 256) { pipes[pipe_n].p = p; pipes[pipe_n++].name = name; } }
void crumb_draw(unsigned corners, void* pipe, int layer)
{
	if (crumb_on <= 0) return;
	const char* pn = "?"; for (int i = pipe_n; i--;) if (pipes[i].p == pipe) { pn = pipes[i].name; break; }
	now_[layer].draws++; now_[layer].corners += corners; if (crumb_bg) { bg_draws++; bg_corners += corners; }
	Part* q = now_[layer].part; int n = now_[layer].n, i = n;
	while (i-- > 0) if (q[i].name == name_ && q[i].pipe == pn) break;
	if (i < 0) { i = n < PARTS ? now_[layer].n++ : PARTS - 1; if (n < PARTS) q[i] = (Part) { name_, pn, crumb_bg, 0, 0 }; else q[i].name = "and others"; }
	q[i].draws++; q[i].corners += corners;
}
typedef struct { const char* name; void* pipe; int bg; } CrumbNote;
const char* crumb_who(int* bg) { *bg = crumb_bg; return name_; }
void crumb_list(const CrumbNote* c, unsigned corners)   // a painted glow step, named when it is sent
{
	const char* n = name_; const int b = crumb_bg; name_ = c->name; crumb_bg = c->bg;
	crumb_draw(corners, c->pipe, 1);
	name_ = n; crumb_bg = b;
}
void crumb_tex(unsigned bytes) { tex_kb += bytes >> 10; }
void crumb_new_tex(const WGPUTextureDescriptor* d)
{
	const double mb = (double) d->size.width * d->size.height * d->size.depthOrArrayLayers * (d->sampleCount ? d->sampleCount : 1) * 4 / 1048576;
	if (mb >= 8) { fprintf(stderr, "[store] new picture store %ux%u x%u, %u samples, about %.0f MB, while drawing %s\n", d->size.width, d->size.height, d->size.depthOrArrayLayers, d->sampleCount, mb, name_); fflush(stderr); }
}
int crumb_cut(void)
{
	if (crumb_on <= 0 || now_[0].draws == 0) return 0;
	return crumb_force || now_[0].corners >= (unsigned) corners_max || now_[0].draws >= (unsigned) draws_max;
}
static void on_done(WGPUQueueWorkDoneStatus s, WGPUStringView m, void* u, void* v)
{
	(void) m; (void) v; const unsigned id = (unsigned) (uintptr_t) u;
	if (s != WGPUQueueWorkDoneStatus_Success) { lost = 1; return; }
	if (ring[id % PIECES].id == id) ring[id % PIECES].done = ms();
}
void crumb_send(WGPUQueue q, size_t n, const WGPUCommandBuffer* c, const char* what, int layer)   // layer < 0: names nothing
{
	const unsigned id = next_id; Piece* p = &ring[id % PIECES];
	p->id = 0; p->frame = frame; p->nth = ++nth; p->what = what; p->told = 0; p->done = 0; p->n = 0; p->draws = p->corners = 0; p->tex_kb = tex_kb; tex_kb = 0;
	int bg = 0;
	if (layer >= 0)
	{
		p->n = now_[layer].n; p->draws = now_[layer].draws; p->corners = now_[layer].corners; memcpy(p->part, now_[layer].part, sizeof(Part) * p->n); memset(&now_[layer], 0, sizeof(now_[layer]));
		for (int i = 0; i < p->n; i++) bg |= p->part[i].bg;
	}
	if (layer == 0) crumb_force = 0;
	p->sent = ms(); MemoryBarrier(); p->id = id; next_id = id + 1;
	wgpuQueueSubmit(q, n, c);
	if (test_at && frame >= (unsigned) test_at && (test_glow ? layer == 1 && p->draws : bg)) { test_at = 0; fprintf(stderr, "[piece] TEST: piece %u of frame %u will look stuck\n", p->nth, frame); return; }   // its answer is never asked for
	WGPUQueueWorkDoneCallbackInfo i = {0}; i.mode = WGPUCallbackMode_AllowSpontaneous; i.callback = on_done; i.userdata1 = (void*) (uintptr_t) id;
	wgpuQueueOnSubmittedWorkDone(q, i);
	if (waits)
	{
		const double t = ms(); wgpuDevicePoll(dev, 1, NULL); polled = ms();
		const int k = layer == 1 ? 2 : bg ? 0 : 1; const double took = polled - t;
		cost[k] += took; cost_n[k]++; if (took > cost_top[k]) cost_top[k] = took;
	}
}
void crumb_pass(WGPUDevice d, WGPUQueue q, WGPUCommandBuffer c, const char* label, unsigned w, unsigned h)
{
	static struct { const char* label; unsigned w, h; char* text; } seen[512]; static int n; int i = 0;   // the text has to outlive the piece
	while (i < n && (seen[i].label != label || seen[i].w != w || seen[i].h != h)) i++;
	if (i == n && n < 511) { n++; seen[i].label = label; seen[i].w = w; seen[i].h = h; seen[i].text = malloc(120); snprintf(seen[i].text, 120, "GLOW STEP %s, %u x %u", label, w, h); }
	dev = d; crumb_send(q, 1, &c, i < 511 ? seen[i].text : label, 1);
}
void crumb_submit(WGPUDevice d, WGPUQueue q, size_t n, const WGPUCommandBuffer* c)
{
	if (crumb_start() <= 0) { wgpuQueueSubmit(q, n, c); return; }
	dev = d;
	if (n > 1) crumb_send(q, n - 1, c, "what is left of the glow and shadow layers", 1);
	crumb_send(q, 1, c + n - 1, "the picture", 0);
}
void crumb_one(WGPUQueue q, const WGPUCommandBuffer* c, const char* what)
{
	if (crumb_on <= 0) wgpuQueueSubmit(q, 1, c); else crumb_send(q, 1, c, what, -1);
}
void crumb_frame(void)
{
	frame++; nth = 0; if (bg_draws != bg_was) bg_frames++; bg_was = bg_draws;
	if (waits && ++cost_frames == 300)
	{
		fprintf(stderr, "[cost] chip ms per frame: background %.1f (worst piece %.0f, %.1f pieces), everything else %.1f (worst %.0f, %.1f pieces), glows %.1f (worst %.0f)\n", cost[0] / 300, cost_top[0], cost_n[0] / 300.0, cost[1] / 300, cost_top[1], cost_n[1] / 300.0, cost[2] / 300, cost_top[2]);
		fflush(stderr); memset(cost, 0, sizeof(cost)); memset(cost_top, 0, sizeof(cost_top)); memset(cost_n, 0, sizeof(cost_n)); cost_frames = 0;
	}
}
