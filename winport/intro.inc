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
#define BAR_WAIT 12   // ticks: all black, the first pictures are slow to make
#define BAR_IN 14     // ticks: the black fades (COVER_FADE), the bar at 0
#define BAR_FILL 68   // ticks: 0 to 100, 1.5 s
#define BAR_FULL 38   // ticks: full, as long as in the file (the bar's frames 101 to 138)
static int g_bbr_load = -1;   // ticks the bar has been up; -1 = not showing
static int g_bbr_wipe;        // the wipe after the bar: 1, then one more for each of its two sounds

// The gummy bear on the shop's blue button: its teeth were a jagged tracing with a dark blob and one loose tooth,
// a smudge at that size. The same points now make four clean teeth. Row of path_data after the shape's first
// (1578178, shape 1774), then x and y in tenths of a twip.
static const int16_t bbr_teeth[][3] = {
	{540,-1040,2216}, {541,-1014,2179}, {542,-988,2142}, {543,-953,2114}, {544,-915,2091}, {545,-874,2073},
	{546,-829,2074}, {547,-784,2077}, {548,-739,2080}, {549,-675,2085}, {550,-675,2098}, {551,-675,2111},
	{552,-675,2156}, {553,-675,2201}, {554,-675,2246}, {555,-675,2291}, {556,-675,2336}, {557,-675,2382},
	{558,-675,2427}, {559,-675,2472}, {560,-675,2517}, {561,-675,2562}, {562,-675,2607}, {563,-675,2670},
	{564,-700,2656}, {565,-740,2635}, {566,-759,2624}, {567,-779,2613}, {568,-819,2592}, {569,-858,2570},
	{570,-887,2535}, {571,-915,2500}, {572,-943,2464}, {573,-967,2426}, {574,-988,2386}, {575,-1004,2344},
	{576,-1021,2302}, {577,-1040,2255}, {578,-1040,2216}, {581,325,2061}, {582,325,2157}, {583,325,2254},
	{584,325,2447}, {585,325,2641}, {586,442,2631}, {587,576,2493}, {588,680,2218}, {589,658,2131},
	{590,355,2054}, {591,325,2061}, {629,-125,2177}, {630,32,2135}, {631,215,2087}, {632,215,2223},
	{633,215,2386}, {634,215,2549}, {635,215,2738}, {636,86,2780}, {637,-125,2780}, {638,-125,2665},
	{639,-125,2502}, {640,-125,2421}, {641,-125,2339}, {642,-125,2177}, {665,-565,2102}, {666,-565,2169},
	{667,-565,2236}, {668,-565,2370}, {669,-565,2504}, {670,-565,2638}, {671,-539,2685}, {672,-514,2732},
	{673,-384,2764}, {674,-235,2780}, {675,-235,2663}, {676,-235,2529}, {677,-235,2395}, {678,-235,2261},
	{679,-312,2189}, {680,-538,2111}, {681,-565,2102}, {684,-180,2500}, {685,-180,2500}, {686,-180,2500},
	{687,-180,2500}, {688,-180,2500}, {689,-180,2500}, {690,-180,2500}, {691,-180,2500}, {692,-180,2500},
	{693,-180,2500}, {694,-180,2500}, {695,-180,2500}, {696,-180,2500}, {697,-180,2500}, {698,-180,2500},
	{699,-180,2500}, {700,-180,2500}, {701,-180,2500}, {702,-180,2500}, {705,-180,2500}, {706,-180,2500},
	{709,-180,2500}, {710,-180,2500}, {711,-180,2500}, {714,-180,2500}, {715,-180,2500}, {716,-180,2500},
	{717,-180,2500}, {718,-180,2500}, {719,-180,2500}, {720,-180,2500}, {723,-180,2500}, {724,-180,2500},
	{725,-180,2500}, {726,-180,2500}, {727,-180,2500}, {728,-180,2500}, {729,-180,2500}, {730,-180,2500},
	{731,-180,2500}, {732,-180,2500}, {735,-180,2500}, {736,-180,2500}, {737,-180,2500}, {740,-180,2500},
	{741,-180,2500}, {742,-180,2500}, {745,-180,2500}, {746,-180,2500}, {747,-180,2500}, {750,-180,2500},
	{751,-180,2500}, {752,-180,2500}, {755,-180,2500}, {756,-180,2500}, {757,-180,2500}, {758,-180,2500},
	{759,-180,2500}, {760,-180,2500}, {761,-180,2500}, {762,-180,2500}, {763,-180,2500}, {766,-180,2500},
	{767,-180,2500}, {770,-180,2500}, {771,-180,2500}, {772,-180,2500}, {775,-180,2500}, {776,-180,2500},
	{777,-180,2500}, {780,-180,2500}, {781,-180,2500}, {782,-180,2500}, {783,-180,2500}, {784,-180,2500}
};
__attribute__((constructor)) static void bbr_teeth_fix(void)
{
	extern float path_data[][3];
	float (*p)[3] = path_data + 1578178;
	const char* off = getenv("BBR_TEETH");
	if ((off != NULL && off[0] == '0') || p[540][0] != 5.0f || p[540][1] != -82.0f || p[540][2] != 214.0f) return;   // not this game's table
	for (size_t i = 0; i < sizeof(bbr_teeth) / sizeof(bbr_teeth[0]); i++)
		for (int c = 0; c < 2; c++) p[bbr_teeth[i][0]][1 + c] = bbr_teeth[i][1 + c] / 10.0f;
}

static Avm2Object* bbr_child(Avm2Context* ctx, Avm2Object* of, const char* name);

// Without the intro the game would be seen setting itself up (the plain purple, then the menu buttons, then the
// title). A black cover lies over it until the title has come in, then fades. The same one lies over the loading bar
// until that is in its place.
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
	if (g_bbr_load == 0) return;   // the loading bar is not up yet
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
		bbr_cover_begin(ctx, "black until the loading bar is in its place");
		x->playing = 0;   // it stays on frame 1 while the bar is up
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
	static int wait = BAR_WAIT;
	const int t = wait > 0 ? 0 : g_bbr_load++;
	if (wait > 0) wait--;
	if (p == NULL || p->timeline == NULL || t >= BAR_IN + BAR_FILL + BAR_FULL) return 0;

	// The other clips have no code here to stop them: the ad box off the screen, the two logos at rest.
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, g_bbr_intro);
	Avm2Object* ads = bbr_child(ctx, g_bbr_intro, "adBox");
	bbr_hold(ctx, ads, 16);   // "noAds"
	for (uint32_t i = 0; i < x->render_len; i++)
		if (x->render_list[i] != pre && x->render_list[i] != ads) bbr_still(ctx, x->render_list[i]);

	// Logo and bar are at rest from the start, under the black: sliding in, they showed at the widescreen's sides first.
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
	if (g_bbr_wipe == 3 && x->current_frame >= 21) { g_bbr_wipe = 0; run_goto(ctx, g_bbr_intro, 40, 0); }   // its frame 22: gotoAndPlay("JBIntro")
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

