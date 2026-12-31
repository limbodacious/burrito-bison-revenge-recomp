// The Juicy Beast intro, as the original file around the game showed it (added to avm2_display.c by
// tools/patch_win.py). First its loading bar (main frame 1 and a wipe, frames 2 to 22), then from
// "JBIntro" (frame 40): fade in, the beast (it holds the timeline until it is done), then a wipe. The game
// starts under the wipe at frame 70, and the wipe is gone at frame 79. Its own code (ads, domain check,
// Kongregate, the bar) is left out in tools/gen_movies.py, so what that code did is done here.
// BBR_LOADBAR=0 leaves the bar out. BBR_NOINTRO=1 goes straight to the game: black, then the title fades in.
#include <audio/audio.h>
static Avm2Object* g_bbr_intro;
static Avm2Context* g_bbr_ctx;
void bbr_state_context(Avm2Context* ctx) { g_bbr_ctx = ctx; }
static int g_bbr_game_started;

// The loading bar. Flash filled it while the file came in; here all of it is in memory already, so it fills
// over a set time. Flash then slid in a PLAY button and waited for it; this goes on by itself.
#define BAR_IN 14     // ticks: the bar at 0, the first pictures are slow to make
#define BAR_FILL 68   // ticks: 0 to 100, 1.5 s
#define BAR_FULL 38   // ticks: full, as long as in the file (the bar's frames 101 to 138)
static int g_bbr_load = -1;   // ticks the bar has been up; -1 = not showing
int bbr_bar_up;               // 1 = the bar, or the wipe after it, is on the screen (tools/patch_sprites.py)
static int g_bbr_wipe;        // the wipe after the bar: 1, then one more for each of its two sounds

static Avm2Object* bbr_child(Avm2Context* ctx, Avm2Object* of, const char* name);

// Without the intro the game would be seen setting itself up (the plain purple, then the menu buttons, then the
// title). A black cover lies over it until the title has come in, then fades.
#define COVER_FADE 8      // ticks: under a fifth of a second
#define COVER_MOST 450    // ticks: it goes after 10 s even if the title is not found
#define TITLE_READY 18    // the title's frame to start at: the fade ends as the title stops moving (25)
static Avm2Object* g_bbr_cover;
static int g_bbr_cover_ticks, g_bbr_cover_fade;

static void bbr_cover_begin(Avm2Context* ctx, const char* why)
{
	g_timeline_instantiation = 1;   // no name of its own, so the game's names stay the same
	Avm2Object* o = display_alloc_instance(ctx, ctx->builtins.sprite_class);
	g_timeline_instantiation = 0;
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, o);
	Avm2DisplayObjectExt* sext = avm2_display_ext_of(ctx, ctx->stage);
	if (x == NULL || sext == NULL) return;
	x->constructed = 1;
	x->mouse_enabled = 0;
	x->depth = 30000;   // over the game
	x->parent = ctx->stage;
	mark_attached(ctx, x, ctx->stage);
	replace_at_depth(ctx, sext, o, 30000);
	g_bbr_cover = o;
	const Avm2Value g = avm2_get_public_property(ctx, avm2_object_value(o), "graphics", 8, NULL);
	const Avm2Value fill[2] = { avm2_number(0), avm2_number(1) };
	const Avm2Value rect[4] = { avm2_number(-1000), avm2_number(-1000), avm2_number(2720), avm2_number(2480) };   // widescreen too
	avm2_call_public_property(ctx, g, "beginFill", 9, fill, 2);
	avm2_call_public_property(ctx, g, "drawRect", 8, rect, 4);
	avm2_call_public_property(ctx, g, "endFill", 7, NULL, 0);
	fprintf(stderr, "[intro] %s\n", why);
}

static Avm2Object* bbr_find(Avm2Context* ctx, Avm2Object* of, const char* name, int deep)
{
	Avm2Object* o = bbr_child(ctx, of, name);
	Avm2DisplayObjectExt* p = of != NULL ? avm2_display_ext_of(ctx, of) : NULL;
	for (uint32_t i = 0; o == NULL && deep > 0 && p != NULL && i < p->render_len; i++)
		o = bbr_find(ctx, p->render_list[i], name, deep - 1);
	return o;
}

static void bbr_cover_step(Avm2Context* ctx)
{
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, g_bbr_cover);
	if (g_bbr_cover_fade == 0 && g_bbr_intro == NULL)
	{
		Avm2Object* title = bbr_find(ctx, ctx->root, "s_splash", 3);
		Avm2DisplayObjectExt* t = title != NULL ? avm2_display_ext_of(ctx, title) : NULL;
		const int ready = t != NULL && t->visible && t->current_frame >= TITLE_READY;
		if (!ready && ++g_bbr_cover_ticks < COVER_MOST) return;
		fprintf(stderr, "[intro] %s, tick %d\n", ready ? "title is in: fading" : "title not found: fading", g_bbr_cover_ticks);
	}
	if (++g_bbr_cover_fade <= COVER_FADE)
	{
		avm2_set_public_property(ctx, avm2_object_value(g_bbr_cover), "alpha", 5,
		                         avm2_number(1.0 - (double) g_bbr_cover_fade / COVER_FADE));
		return;
	}
	Avm2DisplayObjectExt* sext = avm2_display_ext_of(ctx, ctx->stage);
	remove_child_from_depth_list(sext, g_bbr_cover);
	render_list_remove(sext, g_bbr_cover);
	x->parent = NULL;
	g_bbr_cover = NULL;
}

static int bbr_bar_step(Avm2Context* ctx);

void bbr_intro_begin(Avm2Context* ctx)
{
	MovieEntry* e = findMovieEntry("intro.swf");
	const char* off = getenv("BBR_NOINTRO");
	if (ctx->stage == NULL || ctx->root == NULL) return;
	if (e == NULL || (off != NULL && off[0] == '1')) { bbr_cover_begin(ctx, "off: black until the title"); return; }
	if (g_child_movie_count >= AVM2_MAX_CHILD_MOVIES) return;
	const Avm2MovieTables* t = (const Avm2MovieTables*) e->avm2_tables;
	const Avm2DomainScope* scope = avm2_domain_scope_new(ctx, avm2_domain_root_scope(ctx));
	avm2_abc_register_movie(ctx, t, scope);
	g_child_movies[g_child_movie_count++] = t;

	g_timeline_instantiation = 1;
	Avm2Object* mc = display_alloc_instance(ctx, ctx->builtins.movieclip_class);
	g_timeline_instantiation = 0;
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, mc);
	x->char_id = (uint16_t) t->char_id_base;
	x->movie_scope = scope;
	x->timeline = timeline_for_char(x->char_id);
	if (x->timeline == NULL) { fprintf(stderr, "[intro] no timeline, skipped\n"); return; }
	x->instantiated_by_timeline = 1;
	run_frame_internal(ctx, mc, 1);
	flush_queued_places(ctx, mc);
	x->constructed = 1;
	display_run_constructor_catching(ctx, mc, NULL);

	// The game waits off the stage; it has not run anything yet.
	Avm2DisplayObjectExt* sext = avm2_display_ext_of(ctx, ctx->stage);
	remove_child_from_depth_list(sext, ctx->root);
	render_list_remove(sext, ctx->root);
	x->depth = 1;
	x->parent = ctx->stage;
	mark_attached(ctx, x, ctx->stage);
	replace_at_depth(ctx, sext, mc, 1);
	g_bbr_intro = mc;
	const char* bar = getenv("BBR_LOADBAR");
	if (bar != NULL && bar[0] == '0')
	{
		run_goto(ctx, mc, 40, 0);
		x->playing = 1;
	}
	else
	{
		g_bbr_load = 0;
		bbr_bar_up = 1;
		x->playing = 0;   // it stays on frame 1 while the bar is up
		bbr_bar_step(ctx);   // all in its place before the first picture
	}
	fprintf(stderr, "[intro] start\n");
}

static Avm2Object* bbr_child(Avm2Context* ctx, Avm2Object* of, const char* name)
{
	Avm2DisplayObjectExt* p = of != NULL ? avm2_display_ext_of(ctx, of) : NULL;
	for (uint32_t i = 0; p != NULL && i < p->render_len; i++)
	{
		Avm2DisplayObjectExt* c = avm2_display_ext_of(ctx, p->render_list[i]);
		if (c != NULL && c->name != NULL && c->name->len == strlen(name) && memcmp(c->name->utf8, name, c->name->len) == 0)
			return p->render_list[i];
	}
	return NULL;
}

static void bbr_hold(Avm2Context* ctx, Avm2Object* o, uint16_t frame)   // a clip stays on this frame
{
	Avm2DisplayObjectExt* c = o != NULL ? avm2_display_ext_of(ctx, o) : NULL;
	if (c == NULL || c->timeline == NULL) return;
	if (c->current_frame != frame) run_goto(ctx, o, frame, 0);
	c->playing = 0;
}

// The logos on the loading screen, by character at the intro's id base: 4020 [adult swim] games, 4017 JUICY BEAST
// (the beast's own intro after it is another one). Unset follows original_shop.
static int bbr_logo_shown(const char* name)
{
	const char* v = getenv(name);
	if (v == NULL) v = getenv("BBR_MONEY_BUTTON");
	return v != NULL && v[0] == '1';
}

static void bbr_hide_logo(Avm2Context* ctx)
{
	static int swim = -1, juicy;
	if (swim < 0) { swim = bbr_logo_shown("BBR_SHOW_LOADLOGO"); juicy = bbr_logo_shown("BBR_SHOW_JUICYLOGO"); }
	Avm2DisplayObjectExt* x = swim && juicy ? NULL : avm2_display_ext_of(ctx, g_bbr_intro);
	for (uint32_t i = 0; x != NULL && i < x->render_len; i++)
	{
		Avm2DisplayObjectExt* c = avm2_display_ext_of(ctx, x->render_list[i]);
		if (c != NULL && ((c->char_id == 4020 && !swim) || (c->char_id == 4017 && !juicy)) && c->visible)
			avm2_set_public_property(ctx, avm2_object_value(x->render_list[i]), "visible", 7, avm2_bool(0));
	}
}

static void bbr_still(Avm2Context* ctx, Avm2Object* o)   // a clip and all in it stay on frame 1
{
	bbr_hold(ctx, o, 1);
	Avm2DisplayObjectExt* c = avm2_display_ext_of(ctx, o);
	for (uint32_t i = 0; c != NULL && i < c->render_len; i++) bbr_still(ctx, c->render_list[i]);
}

// One tick of the bar. Returns 0 when it is over (or cannot be shown).
static int bbr_bar_step(Avm2Context* ctx)
{
	Avm2Object* pre = bbr_child(ctx, g_bbr_intro, "preloader");
	Avm2DisplayObjectExt* p = pre != NULL ? avm2_display_ext_of(ctx, pre) : NULL;
	const int t = g_bbr_load++;
	bbr_hide_logo(ctx);
	if (p == NULL || p->timeline == NULL || t >= BAR_IN + BAR_FILL + BAR_FULL) return 0;

	// The other clips have no code here to stop them: the ad box off the screen, the two logos at rest.
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, g_bbr_intro);
	Avm2Object* ads = bbr_child(ctx, g_bbr_intro, "adBox");
	bbr_hold(ctx, ads, 16);   // "noAds"
	for (uint32_t i = 0; i < x->render_len; i++)
		if (x->render_list[i] != pre && x->render_list[i] != ads) bbr_still(ctx, x->render_list[i]);

	// Logo and bar are at rest from the start, from the first picture: sliding in, they showed at the widescreen's sides first.
	bbr_hold(ctx, pre, 91);   // "noAds" (54 on), at its stop(); 92 on is the PLAY button

	int percent = t <= BAR_IN ? 0 : (t - BAR_IN) * 100 / BAR_FILL;
	if (percent > 100) percent = 100;
	Avm2Object* bar = bbr_child(ctx, pre, "bar");
	bbr_hold(ctx, bar, (uint16_t) (percent > 0 ? percent : 1));
	Avm2Object* text = bbr_child(ctx, bbr_child(ctx, bar, "symb"), "text");
	if (text != NULL)
	{
		char s[8];
		const int n = snprintf(s, sizeof(s), "%d", percent);
		avm2_set_public_property(ctx, avm2_object_value(text), "text", 4, avm2_string(avm2_string_new(ctx, s, (uint32_t) n)));
	}
	return 1;
}

void bbr_intro_step(Avm2Context* ctx)
{
	extern void bbr_state_context(Avm2Context*);
	bbr_state_context(ctx);
	if (g_bbr_cover != NULL) bbr_cover_step(ctx);
	if (g_bbr_intro == NULL) return;
	bbr_hide_logo(ctx);
	Avm2DisplayObjectExt* sext = avm2_display_ext_of(ctx, ctx->stage);
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, g_bbr_intro);
	if (g_bbr_load >= 0)
	{
		if (bbr_bar_step(ctx)) return;
		g_bbr_load = -1;
		g_bbr_wipe = 1;
		x->playing = 1;   // on from frame 1: the wipe
		fprintf(stderr, "[intro] loading bar done\n");
	}
	// The sounds its timeline starts (tools/start_sounds.py lists them; the runtime skips StartSound tags in
	// this kind of file): the wipe after the bar with frames 3 and 13, the beast with frame 50, the last wipe
	// with frame 71. This runs one frame ahead.
	// The 0 before the last two: how many times more, so each call plays once.
	if (g_bbr_wipe == 1 && x->current_frame >= 2) { g_bbr_wipe = 2; audio_start_sound(ctx->app, 4044, 0, 0, 0, 0); }
	if (g_bbr_wipe == 2 && x->current_frame >= 12) { g_bbr_wipe = 3; audio_start_sound(ctx->app, 4044, 0, 0, 0, 0); }
	if (g_bbr_wipe == 3 && x->current_frame >= 21) { g_bbr_wipe = 0; bbr_bar_up = 0; run_goto(ctx, g_bbr_intro, 40, 0); }   // its frame 22: gotoAndPlay("JBIntro")
	static int sounds;
	if (sounds == 0 && x->current_frame >= 49) { sounds = 1; audio_start_sound(ctx->app, 4067, 0, 0, 0, 0); }
	if (sounds == 1 && x->current_frame >= 70) { sounds = 2; audio_start_sound(ctx->app, 4044, 0, 0, 0, 0); }
	if (!g_bbr_game_started && x->current_frame >= 70)
	{
		g_bbr_game_started = 1;
		if (x->render_len > 0) full_remove_child(ctx, x, x->render_list[0]);   // the backdrop, it was under the game
		replace_at_depth(ctx, sext, ctx->root, 0);
		avm2_display_mark_frame_work(ctx, ctx->root);
		fprintf(stderr, "[intro] game starts\n");
	}
	if (x->current_frame >= 79)
	{
		remove_child_from_depth_list(sext, g_bbr_intro);
		render_list_remove(sext, g_bbr_intro);
		x->parent = NULL;
		g_bbr_intro = NULL;
		fprintf(stderr, "[intro] done\n");
	}
}

