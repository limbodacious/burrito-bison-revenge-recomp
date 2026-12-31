// Smooth drawing. The game steps 45 times a second as before; between two steps the picture is drawn once
// for every one the screen shows, with each object's place, turn and size part way between the last two
// steps (so what is seen is one step old). No script runs for it, and the steps keep their times.
//
// After a step the display tree is read and compared with the step before. To draw, the in-between values are
// written into the objects, the tree is drawn, and the real values are put back before anything else runs.
//
// Off unless asked for. BBR_SMOOTH=auto (smooth_drawing = 1 in settings.ini) starts on, switches off when steps
// run late or the PC is too busy, and tries again later. BBR_SMOOTH=0 / 1 forces it.
// Hooks: tools/patch_smooth.py.
//
// keep_speed (BBR_SKIP, on unless 0; test runs only with 1): a step that is late is not drawn, at most two in a row,
// so a slow PC shows fewer pictures and the game keeps its speed. Not together with smooth drawing.
// BBR_SKIPTEST=<ms> makes each picture take that much longer, to try it on a fast PC.
#include <math.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include <emscripten.h>
#include <avm2/avm2_globals.h>
#include <avm2/avm2_main.h>
#include <avm2/avm2_object.h>
#include <avm2/avm2_ops.h>
#include <avm2/avm2_error.h>

extern int bbr_smooth_ready(void);                  // these three: avm2_display.c, tools/patch_smooth.py
extern void bbr_smooth_walk(Avm2Context* ctx);
extern int bbr_smooth_poll(Avm2Context* ctx);
extern int avm2_render_present(Avm2Context* ctx);

#define JUMP_ALWAYS 4000.0f   // twips: a step longer than 200 px is a jump
#define JUMP_SUDDEN 800.0f    // over 40 px and unlike the step before it is one too
#define TURN_MAX 1.0f         // radians a step; more is a flip or a swap

// --- what each object was at the last step ----------------------------------
typedef struct
{
	const Avm2Object* obj;
	const Avm2Object* parent;
	const void* bitmap;
	uint32_t step;          // a slot of another step is empty
	int32_t depth, tx, ty;
	float a, b, c, d, dx, dy;
	uint16_t char_id;
	int16_t alpha;
	uint8_t visible;
} Seen;

typedef struct
{
	Avm2DisplayObjectExt* ext;
	float a, b, c, d;                                  // the real values, put back after drawing
	int32_t tx, ty, tx0, ty0;
	float ax, dax, ay, day, sx, dsx, sy, dsy;          // the two axes as angle and length
	uint8_t turns;
} Move;

static Seen* seen[2];
static uint32_t seen_cap, seen_n, step = 2;
static Move* moves;
static uint32_t move_n, move_cap;

static uint32_t hash_of(const Avm2Object* o) { return (uint32_t) (((uint64_t) (uintptr_t) o * 0x9E3779B97F4A7C15ull) >> 40); }

static void forget(void) { step += 2; }   // nothing is "the step before" any more

static int room(uint32_t want)
{
	uint32_t cap = seen_cap ? seen_cap : 4096;
	while (cap < want * 2) cap *= 2;
	if (cap == seen_cap) return 1;
	Seen* a = (Seen*) calloc(cap, sizeof(Seen));
	Seen* b = (Seen*) calloc(cap, sizeof(Seen));
	if (a == NULL || b == NULL) { free(a); free(b); return 0; }
	free(seen[0]); free(seen[1]);
	seen[0] = a; seen[1] = b; seen_cap = cap;
	return 1;
}

static float wrap(float v) { return v > 3.14159265f ? v - 6.28318531f : v < -3.14159265f ? v + 6.28318531f : v; }
static int resized(float a, float b) { return (a > b ? a : b) > 2.0f * (a > b ? b : a) + 0.05f; }

static void moved(const Seen* was, const Seen* now, Avm2DisplayObjectExt* ext)
{
	const float dx = now->dx, dy = now->dy, far = hypotf(dx, dy);
	if (far > JUMP_ALWAYS) return;
	if (far > JUMP_SUDDEN && hypotf(dx - was->dx, dy - was->dy) > JUMP_SUDDEN + 0.5f * hypotf(was->dx, was->dy)) return;
	const int turns = was->a != now->a || was->b != now->b || was->c != now->c || was->d != now->d;
	if (!turns && dx == 0.0f && dy == 0.0f) return;
	Move m = { ext, now->a, now->b, now->c, now->d, now->tx, now->ty, was->tx, was->ty, 0, 0, 0, 0, 0, 0, 0, 0, (uint8_t) turns };
	if (turns)
	{
		m.ax = atan2f(was->b, was->a); m.dax = wrap(atan2f(now->b, now->a) - m.ax);
		m.ay = atan2f(-was->c, was->d); m.day = wrap(atan2f(-now->c, now->d) - m.ay);
		const float sx = hypotf(now->a, now->b), sy = hypotf(now->c, now->d);
		m.sx = hypotf(was->a, was->b); m.sy = hypotf(was->c, was->d);
		if (fabsf(m.dax) > TURN_MAX || fabsf(m.day) > TURN_MAX || resized(sx, m.sx) || resized(sy, m.sy)) return;
		m.dsx = sx - m.sx; m.dsy = sy - m.sy;
	}
	if (move_n == move_cap)
	{
		const uint32_t cap = move_cap ? move_cap * 2 : 512;
		Move* grown = (Move*) realloc(moves, cap * sizeof(Move));
		if (grown == NULL) return;
		moves = grown; move_cap = cap;
	}
	moves[move_n++] = m;
}

static void visit(Avm2Context* ctx, Avm2Object* obj, int deep)
{
	Avm2DisplayObjectExt* ext = avm2_display_ext_of(ctx, obj);
	if (ext == NULL || deep > 64) return;
	if (++seen_n > seen_cap / 2) return;   // counted, so the tables are bigger at the next step
	if (!ext->is_3d)
	{
		const uint32_t mask = seen_cap - 1, h = hash_of(obj);
		const Seen* was = NULL;
		const Seen* prev = seen[(step - 1) & 1];
		for (uint32_t i = h & mask; prev[i].step == step - 1; i = (i + 1) & mask)
			if (prev[i].obj == obj) { was = &prev[i]; break; }
		// the same object, still the same thing in the same place in the tree
		if (was != NULL && (was->parent != ext->parent || was->char_id != ext->char_id || was->depth != ext->depth
		                    || was->bitmap != (const void*) ext->bitmap_data)) was = NULL;
		Seen* cur = seen[step & 1];
		uint32_t i = h & mask;
		while (cur[i].step == step) i = (i + 1) & mask;
		Seen* now = &cur[i];
		*now = (Seen) { obj, ext->parent, (const void*) ext->bitmap_data, step, ext->depth, ext->mtx_tx, ext->mtx_ty,
		                ext->mtx_a, ext->mtx_b, ext->mtx_c, ext->mtx_d,
		                was != NULL ? (float) (ext->mtx_tx - was->tx) : 0.0f, was != NULL ? (float) (ext->mtx_ty - was->ty) : 0.0f,
		                ext->char_id, ext->alpha_fixed8, ext->visible };
		// one that was hidden or clear may have been put somewhere else meanwhile: it appears there
		if (was != NULL && was->visible && was->alpha != 0) moved(was, now, ext);
	}
	Avm2Object* state = avm2_button_state_child(ext);
	if (state != NULL) visit(ctx, state, deep + 1);
	for (uint32_t i = 0; i < ext->render_len; i++) visit(ctx, ext->render_list[i], deep + 1);
}

static void look(Avm2Context* ctx)
{
	move_n = 0;
	if (ctx->stage == NULL || !room(seen_n)) return;
	step++;
	seen_n = 0;
	visit(ctx, ctx->stage, 0);
}

// --- one picture ------------------------------------------------------------
static void blend(float at)
{
	for (uint32_t i = 0; i < move_n; i++)
	{
		const Move* m = &moves[i];
		Avm2DisplayObjectExt* e = m->ext;
		e->mtx_tx = m->tx0 + (int32_t) lrintf((float) (m->tx - m->tx0) * at);
		e->mtx_ty = m->ty0 + (int32_t) lrintf((float) (m->ty - m->ty0) * at);
		if (!m->turns) continue;
		const float ax = m->ax + m->dax * at, ay = m->ay + m->day * at, sx = m->sx + m->dsx * at, sy = m->sy + m->dsy * at;
		e->mtx_a = cosf(ax) * sx; e->mtx_b = sinf(ax) * sx;
		e->mtx_c = -sinf(ay) * sy; e->mtx_d = cosf(ay) * sy;
	}
}

static void put_back(void)
{
	for (uint32_t i = 0; i < move_n; i++)
	{
		const Move* m = &moves[i];
		m->ext->mtx_a = m->a; m->ext->mtx_b = m->b; m->ext->mtx_c = m->c; m->ext->mtx_d = m->d;
		m->ext->mtx_tx = m->tx; m->ext->mtx_ty = m->ty;
	}
}

// --- when to do it ----------------------------------------------------------
static int forced = -1, on, fresh, fails, rest;
static double every = 1000.0 / 60.0, slot, cost;   // ms between pictures, the next one's time, ms one takes
static struct { int ticks, late, draws; double used, draw; } w;

static void screen_rate(void)
{
	int n = 0;
	float hz = 0.0f;
	SDL_Window** all = SDL_GetWindows(&n);
	if (all != NULL && n > 0)
	{
		const SDL_DisplayMode* m = SDL_GetCurrentDisplayMode(SDL_GetDisplayForWindow(all[0]));
		if (m != NULL) hz = m->refresh_rate;
	}
	SDL_free(all);
	if (hz < 1.0f) hz = 60.0f;
	const double k = ceil((double) hz / 150.0);   // 240 Hz: every second picture of the screen
	every = 1000.0 * k / (double) hz * 1.002;     // a shade slower than the screen, so no queue builds up to wait in
}

static int out_of_sight(void)
{
	int n = 0;
	SDL_Window** all = SDL_GetWindows(&n);
	const int hidden = all != NULL && n > 0 && (SDL_GetWindowFlags(all[0]) & (SDL_WINDOW_MINIMIZED | SDL_WINDOW_HIDDEN)) != 0;
	SDL_free(all);
	return hidden;
}

static void start_up(void)
{
	static int done;
	if (done) return;
	done = 1;
	const char* e = getenv("BBR_SMOOTH");
	const char* fps = getenv("BBR_FPS");
	if (e != NULL && strcmp(e, "auto") == 0) forced = -1;
	else forced = e != NULL && e[0] != 0 && e[0] != '0';
	if (fps != NULL && atoi(fps) == 2) forced = 0;   // no waiting then, so nothing would be drawn
	screen_rate();
	on = forced != 0;
}

static void drew(double took)
{
	w.draw += took; w.draws++;
	cost = cost == 0.0 ? took : cost * 0.9 + took * 0.1;
}

// at: 0 = the step before, 1 = the last step
static void picture(Avm2Context* ctx, double at)
{
	const double t0 = emscripten_get_now();
	const int part = at < 1.0;
	if (part) blend(at < 0.0 ? 0.0f : (float) at);
	Avm2TryFrame top;
	avm2_try_push_catch_all(ctx, &top);
	if (setjmp(top.jb) == 0) bbr_smooth_walk(ctx);
	avm2_try_pop_frame(&top);
	if (part) put_back();
	drew(emscripten_get_now() - t0);
}

// Every 90 steps (2 s), or as soon as 10 of them were late.
static void judge(double period)
{
	if (w.ticks < 90 && w.late < 10) return;
	screen_rate();
	const double used = w.used / w.ticks, draw = w.draws ? w.draw / w.draws : 0.0, n = period / every;
	if (getenv("BBR_FPS") != NULL && on)
		fprintf(stderr, "[smooth] %.0f pictures a second, %.1f ms each, %d late steps\n", w.draws * 1000.0 / (w.ticks * period), draw, w.late);
	if (forced < 0 && on)
	{
		if (w.late >= 10 || used + n * draw > 0.85 * period || draw > 0.35 * period)
		{
			on = 0; fails++; rest = 15 << fails;   // 1 min, 2 min, then not again in this run
			fprintf(stderr, "[smooth] off: this PC is too busy (step %.1f ms, picture %.1f ms, %d late)\n", used, draw, w.late);
		}
	}
	else if (forced < 0 && fails < 3)
	{
		if (rest > 0) rest--;
		else if (every < period * 0.9 && w.late <= 2 && draw < 0.3 * period && used + (n - 1.0) * draw < 0.7 * period)
		{
			on = 1; forget();
			fprintf(stderr, "[smooth] on: a picture every %.1f ms\n", every);
		}
	}
	memset(&w, 0, sizeof(w));
}

static int skipping = -1;
static double step_due, step_ms;   // when this step was due, and how long one is
int bbr_skip_on(void)
{
	if (skipping < 0)
	{
		const char* e = getenv("BBR_SKIP");
		const char* fps = getenv("BBR_FPS");
		skipping = e != NULL ? e[0] != '0' : !(getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP"));
		if (fps != NULL && atoi(fps) == 2) skipping = 0;
	}
	return skipping;
}

static int draw_or_skip(Avm2Context* ctx)
{
	static int row, skipped, steps, slow = -1;
	if (slow < 0) { const char* e = getenv("BBR_SKIPTEST"); slow = e != NULL ? atoi(e) : 0; }
	if (++steps == 225)
	{
		if (skipped > 0 && getenv("BBR_FPS") != NULL) fprintf(stderr, "[skip] %d of %d pictures left out\n", skipped, steps);
		steps = skipped = 0;
	}
	if (bbr_skip_on() && step_due > 0.0 && row < 2 && emscripten_get_now() > step_due + step_ms)
	{
		row++; skipped++;
		return bbr_smooth_poll(ctx);
	}
	row = 0;
	if (slow > 0) SDL_Delay((Uint32) slow);
	return avm2_render_present(ctx);
}

// In place of avm2_render_present: returns nonzero when the window was closed.
int bbr_smooth_present(Avm2Context* ctx)
{
	start_up();
	fresh = 0;
	if (!bbr_smooth_ready()) return avm2_render_present(ctx);
	if (forced == 0) return draw_or_skip(ctx);
	const int hidden = out_of_sight();
	if (!on || hidden)
	{
		const double t0 = emscripten_get_now();
		const int close = avm2_render_present(ctx);
		if (!hidden) drew(emscripten_get_now() - t0);
		return close;
	}
	const int close = bbr_smooth_poll(ctx);   // once a step, as before: tests count these
	if (!close) { look(ctx); fresh = 1; }     // drawn by bbr_smooth_wait
	return close;
}

// due: when the next step starts. Draws until then; the frame loop sleeps what is left.
void bbr_smooth_wait(Avm2Context* ctx, double due, double period)
{
	start_up();
	step_due = due; step_ms = period;
	if (forced == 0 || !bbr_smooth_ready()) return;
	const double since = due - period;   // when this step was due
	double now = emscripten_get_now(), used = now - since;
	w.ticks++;
	w.late += now > due + 2.0;
	w.used += used < 0.0 ? 0.0 : used > 3.0 * period ? 3.0 * period : used;
	if (fresh)
	{
		fresh = 0;
		if (slot < since || slot > due + every) slot = slot > 0.0 && slot < since ? slot + ceil((since - slot) / every) * every : since;
		int shown = 0;
		while (slot < due)
		{
			now = emscripten_get_now();
			double at = slot < due - cost ? slot : due - cost;   // done before the next step is due
			if (at < now) at = now;
			if (shown && at + cost > due + 2.0) break;           // the step's time comes first
			if (at > now) SDL_DelayPrecise((Uint64) ((at - now) * 1e6));
			picture(ctx, emscripten_get_now() >= due ? 1.0 : (slot - since) / period);
			shown = 1;
			slot += every;
		}
		if (!shown) picture(ctx, 1.0);   // a screen slower than the game
	}
	judge(period);
}
