"""Widescreen (BBR_WIDE=1), in the drawing only; the window's side is winport/win_wide.c. The game's stage
stays 720 wide, so camera, spawning, physics and random numbers are untouched. The picture is 16:9:
- the stage-to-picture matrix is squeezed sideways, which centres the 720 and shows what is left and right of it;
- flying, results, pause, popups: the sides show the world; what InterfaceMain and its hud keep parked wholly
  beside the stage is not drawn;
- full screens (title, comic, shop, loading bar): each is made of a few stage-sized shapes, known by their id in
  the game file (KINDS below). Backgrounds and the paper texture on top are drawn wider, the comic's pages get
  white paper under them, the title's painting is drawn 1.21 x 1.10. Buttons, text and panels stay as they are;
- what sits at the stage's edge moves out to the picture's (MOVED below): the flight's rockets, speed, fire and money,
  the shop's bell with its hand. Really moved, so the mouse agrees. The rocket tutorial's panel (with its arrow and
  close button) and hole go with the rockets, the shop tutorial's arrow with the bell;
- the bison's-face transition is drawn 1.22 times as large about the stage's centre: it just covers the 720x480
  stage as made, and covers the whole 853x480 seen from 1.19 on.
Applied last, to avm2_display.c. Off, nothing differs but one thing, drawn in both shapes of picture: the rocket
tutorial's gummy is the shop's gummy head (BBR_GUMMY), whose grin winport/intro.inc mends."""

FILES = ["avm2_display.c"]

def once(text, what):
    n = text.count(what)
    assert n == 1, f"patch_wide: {n} of {what[:70]!r}"
    return n

def put(text, what, new):
    once(text, what)
    return text.replace(what, new)

# before resolve_shape_geom: which shapes fill a whole screen, by their id in the game file (the intro's are + 4000)
KINDS = r'''// --- Widescreen (tools/patch_wide.py): the shapes that fill a screen ------
enum { BBR_W_STRETCH = 1, BBR_W_PAGE, BBR_W_TITLE, BBR_W_HOLE40, BBR_W_HOLE50, BBR_W_HIDE, BBR_W_FACE, BBR_W_ENDING };
static const struct { uint16_t id, kind; } bbr_wide_ids[] = {
	{ 1592, BBR_W_STRETCH }, { 1598, BBR_W_STRETCH }, { 1790, BBR_W_STRETCH },   // the paper texture; the shop's
	{ 1720, BBR_W_STRETCH }, { 333, BBR_W_STRETCH }, { 1941, BBR_W_STRETCH },    // plain colours: shop, comic, behind all
	{ 1458, BBR_W_STRETCH }, { 1344, BBR_W_STRETCH }, { 1345, BBR_W_STRETCH },   // darkening; new opponent's stripes
	{ 1853, BBR_W_PAGE }, { 1594, BBR_W_PAGE }, { 1585, BBR_W_PAGE },            // comic pages 2 to 4
	{ 1890, BBR_W_TITLE },
	{ 473, BBR_W_HOLE40 }, { 1607, BBR_W_HOLE40 }, { 1676, BBR_W_HOLE50 },       // darkening with a hole to look through; HOLE50's is at the rockets
	{ 536, BBR_W_ENDING }, { 537, BBR_W_ENDING }, { 1687, BBR_W_ENDING },
	{ 4002, BBR_W_STRETCH }, { 4021, BBR_W_STRETCH }, { 4048, BBR_W_STRETCH },   // loading bar's paper, the intro's fades
	{ 4049, BBR_W_STRETCH }, { 4050, BBR_W_STRETCH },
	{ 4041, BBR_W_FACE }, { 4043, BBR_W_HIDE },                                 // its face; its own black frame
};
#define BBR_WIDE_IDS (sizeof(bbr_wide_ids) / sizeof(bbr_wide_ids[0]))
static uint32_t bbr_wide_at[BBR_WIDE_IDS];   // where each one's points start, + 1; that is what a placed shape keeps
#define BBR_GUMMY 1444       // the gummy's head in the rocket tutorial's animation
#define BBR_GUMMY_SHOP 1774  // the one on the shop's tab
static uint32_t bbr_gummy_at;
static void bbr_wide_note(uint16_t id, const Avm2DisplayObjectExt* ext)
{
	if (ext->shape_vert_count == 0) return;
	if (id == BBR_GUMMY) bbr_gummy_at = ext->shape_vert_offset + 1;
	for (size_t i = 0; i < BBR_WIDE_IDS; i++) if (bbr_wide_ids[i].id == id) bbr_wide_at[i] = ext->shape_vert_offset + 1;
}
static int bbr_wide_kind_of(const Avm2DisplayObjectExt* ext)
{
	for (size_t i = 0; i < BBR_WIDE_IDS; i++) if (bbr_wide_at[i] == ext->shape_vert_offset + 1) return bbr_wide_ids[i].kind;
	return 0;
}

'''

# before live_mouse_origin: what the mouse and the node walk need
EARLY = r'''// --- Widescreen (tools/patch_wide.py) ------------------------------------
extern int bbr_wide_on(void);
extern int bbr_wide_fly;
static float bbr_wide_ndc[16];
static const float* bbr_wide_base = NULL;          // the movie's own matrix
static const Avm2Object* bbr_wide_parked[256];      // not drawn in this picture
static int bbr_wide_parked_n = 0;
static const Avm2Object* bbr_wide_face = NULL;     // the transition, while it shows in this picture
#define BBR_FACE_SCALE 1.22

static int bbr_wide_is_parked(const Avm2Object* obj)
{
	for (int i = 0; i < bbr_wide_parked_n; i++) if (bbr_wide_parked[i] == obj) return 1;
	return 0;
}

static Mat bbr_wide_face_place(Avm2Context* ctx, const Mat* parent);   // further down
static int bbr_wide_shape(Avm2Context* ctx, Avm2Object* obj, const Avm2DisplayObjectExt* ext, Mat* w, double alpha);
static int bbr_gummy_swap(Avm2Context* ctx, Avm2DisplayObjectExt* ext, Mat* w);
static void bbr_gummy_back(Avm2DisplayObjectExt* ext);

'''

# before avm2_render_walk
WALK = r'''// --- Widescreen (tools/patch_wide.py): each picture --------------------------
static int bbr_wide_kind(const Avm2Object* o, const char* name)   // its class, or one it extends
{
	for (const Avm2Class* c = o->cls; c != NULL; c = c->super_class)
		if (c->name.name != NULL && bbr_named(c, name)) return 1;
	return 0;
}

static int bbr_wide_is_moved(const Avm2Object* obj);   // further down

static void bbr_wide_find(Avm2Context* ctx, Avm2Object* obj, const Mat* parent, int depth,
                          Avm2Object** level, Avm2Object** ui, Mat* ui_world)
{
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, obj);
	if (e == NULL || (depth > 0 && !e->visible)) return;
	Mat own = ext_matrix(e);
	Mat world = mat_mul(parent, &own);
	if (bbr_wide_kind(obj, "InterfaceMain")) { *ui = obj; *ui_world = world; return; }
	if (bbr_wide_kind(obj, "Level")) { *level = obj; return; }
	for (uint32_t i = 0; depth < 6 && i < e->render_len; i++)
		if (e->render_list[i] != NULL) bbr_wide_find(ctx, e->render_list[i], &world, depth + 1, level, ui, ui_world);
}

// Parks what of obj's children is wholly beside the stage. Returns a shown child that covers much of the
// stage (a menu, a fade), or NULL; `hud`, if given, gets the child of that name and it is not judged.
static Avm2Object* bbr_wide_sort(Avm2Context* ctx, Avm2Object* obj, const Mat* world, Avm2Object** hud, Mat* hud_world)
{
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, obj);
	const double sw = ctx->app->width * 20.0, sh = ctx->app->height * 20.0;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		const Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL || !ce->visible || ce->alpha_fixed8 == 0) continue;
		if (bbr_wide_kind(c, "transitionClip2") || bbr_wide_is_moved(c)) continue;   // neither parked nor a cover
		Mat own = avm2_drawn_matrix(c, ce);
		Mat w = mat_mul(world, &own);
		if (hud != NULL && ce->name != NULL && ce->name->utf8 != NULL && !strcmp(ce->name->utf8, "hud"))
		{
			*hud = c;
			*hud_world = w;
			continue;
		}
		Rect r = { 0, 0, 0, 0, 0 };
		bounds_with_transform(ctx, c, &w, &r);
		if (!r.valid) continue;
		if (r.xmax <= 0.0 || r.xmin >= sw)
		{
			if (bbr_wide_parked_n < 256) bbr_wide_parked[bbr_wide_parked_n++] = c;
			continue;
		}
		const double ox = (r.xmax < sw ? r.xmax : sw) - (r.xmin > 0.0 ? r.xmin : 0.0);
		const double oy = (r.ymax < sh ? r.ymax : sh) - (r.ymin > 0.0 ? r.ymin : 0.0);
		if (hud != NULL && ox > 0.0 && oy > 0.0 && ox * oy > 0.4 * sw * sh) return c;
	}
	return NULL;
}

// The same inside a full screen: whatever is wholly beside the stage at any level (or only what has that name).
static void bbr_wide_park(Avm2Context* ctx, Avm2Object* obj, const Mat* world, int depth, const char* only)
{
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, obj);
	const double sw = ctx->app->width * 20.0;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		const Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL || !ce->visible || ce->alpha_fixed8 == 0 || bbr_wide_kind(c, "transitionClip2") || bbr_wide_is_moved(c)) continue;
		Mat own = avm2_drawn_matrix(c, ce);
		Mat w = mat_mul(world, &own);
		Rect r = { 0, 0, 0, 0, 0 };
		bounds_with_transform(ctx, c, &w, &r);
		if (!r.valid || (r.xmin >= 0.0 && r.xmax <= sw)) continue;
		if (r.xmax > 0.0 && r.xmin < sw) { if (depth < 6) bbr_wide_park(ctx, c, &w, depth + 1, only); }
		else if (only != NULL && (ce->name == NULL || ce->name->utf8 == NULL || strcmp(ce->name->utf8, only) != 0)) continue;
		else if (bbr_wide_parked_n < 256) bbr_wide_parked[bbr_wide_parked_n++] = c;
	}
}

// The transition's drawing reaches the picture (it waits below the stage and leaves above it).
static void bbr_wide_find_face(Avm2Context* ctx, Avm2Object* ui, const Mat* world)
{
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, ui);
	const double sh = ctx->app->height * 20.0, cy = sh / 2.0;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		const Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL || !ce->visible || ce->alpha_fixed8 == 0 || !bbr_wide_kind(c, "transitionClip2")) continue;
		Mat own = avm2_drawn_matrix(c, ce);
		Mat w = mat_mul(world, &own);
		Rect r = { 0, 0, 0, 0, 0 };
		bounds_with_transform(ctx, c, &w, &r);
		if (r.valid && cy + BBR_FACE_SCALE * (r.ymin - cy) < sh && cy + BBR_FACE_SCALE * (r.ymax - cy) > 0.0)
			bbr_wide_face = c;
	}
}

// MOVED: objects at the stage's edge go as far out as the picture is wider. Their place itself is changed, once
// each time the timeline or a script sets it: a place other than the one left here is a new one.
extern int bbr_wide_right;
static struct { const Avm2Object* obj; int32_t tx; } bbr_wide_moved[16];
static int bbr_wide_moved_n = 0;

static int bbr_wide_is_moved(const Avm2Object* obj)
{
	for (int i = 0; i < bbr_wide_moved_n; i++) if (bbr_wide_moved[i].obj == obj) return 1;
	return 0;
}

static int bbr_wide_name_is(const Avm2DisplayObjectExt* e, const char* name)
{
	return e->name != NULL && e->name->utf8 != NULL && strcmp(e->name->utf8, name) == 0;
}

// Moves c (a child of something drawn at `world`) to that side, unless it is there already.
static void bbr_wide_shift(Avm2Context* ctx, const Avm2Object* c, Avm2DisplayObjectExt* ce, const Mat* world, double units)
{
	static int next = 0;
	int at = 0;
	while (at < bbr_wide_moved_n && bbr_wide_moved[at].obj != c) at++;
	if (at == bbr_wide_moved_n)
	{
		if (bbr_wide_moved_n < 16) bbr_wide_moved_n++;
		else { at = next; next = (next + 1) % 16; }
		bbr_wide_moved[at].obj = c;
		bbr_wide_moved[at].tx = ce->mtx_tx - 1;   // not where it is: moved below
	}
	if (ce->mtx_tx == bbr_wide_moved[at].tx) return;
	ce->mtx_tx += (int32_t) nearbyint(units * 20.0 / world->a);
	bbr_wide_moved[at].tx = ce->mtx_tx;
}

static double bbr_wide_extra(Avm2Context* ctx)   // stage units the picture is wider on each side
{
	return (ctx->app->height * 16.0 / 9.0 - ctx->app->width) / 2.0;
}

// Moves the children of `in` that have one of these names; 1 = one of them is shown.
static int bbr_wide_move(Avm2Context* ctx, Avm2Object* in, const Mat* world, const char* const* names, int side)
{
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, in);
	int shown = 0;
	if (world->a <= 0.0) return 0;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL) continue;
		int k = 0;
		while (names[k] != NULL && !bbr_wide_name_is(ce, names[k])) k++;
		if (names[k] == NULL) continue;
		bbr_wide_shift(ctx, c, ce, world, side * bbr_wide_extra(ctx));
		if (ce->visible && ce->alpha_fixed8 != 0) shown = 1;
	}
	return shown;
}

// The tutorials that point at something moved. Rockets (tutorial_gameplay23): the panel moves; the dark with the hole
// stays (it keeps the mouse from what is under it), only its drawing moves: BBR_W_HOLE50. Shop, last page: the arrow
// moves with the bell, the words above it only as far as the brown panel under them goes.
static void bbr_wide_tutorial(Avm2Context* ctx, Avm2Object* in, const Mat* world, int depth)
{
	static const char* const way[] = { "page_shop2", "page_shop_symb_63", "shop_tuto2" };
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, in);
	if (world->a <= 0.0) return;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL || !ce->visible) continue;
		if (depth < 0)
		{
			if (bbr_wide_kind(c, "tutorial_rocketslam_symb_131")) bbr_wide_shift(ctx, c, ce, world, -bbr_wide_extra(ctx));
		}
		else if (depth < 3)
		{
			if (!bbr_wide_kind(c, way[depth])) continue;
			Mat own = avm2_drawn_matrix(c, ce);
			Mat w = mat_mul(world, &own);
			bbr_wide_tutorial(ctx, c, &w, depth + 1);
		}
		else if (ce->char_id == 1718) bbr_wide_shift(ctx, c, ce, world, bbr_wide_extra(ctx));
		else if (ce->char_id == 1717) bbr_wide_shift(ctx, c, ce, world, 25.0);
	}
}

static void bbr_wide_edges(Avm2Context* ctx, Avm2Object* ui, const Mat* world)
{
	static const char* const left[] = { "coolDown", "speedMeter", "pantsonfire_meter", "ptsField", NULL };
	static const char* const right[] = { "beginGame", NULL };
	const Avm2DisplayObjectExt* e = avm2_display_ext_of(ctx, ui);
	const double sw = ctx->app->width * 20.0, sh = ctx->app->height * 20.0;
	for (uint32_t i = 0; e != NULL && i < e->render_len; i++)
	{
		Avm2Object* c = e->render_list[i];
		const Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL) continue;
		Mat own = avm2_drawn_matrix(c, ce);
		Mat w = mat_mul(world, &own);
		if (bbr_wide_kind(c, "hud_symb2")) (void) bbr_wide_move(ctx, c, &w, left, -1);
		else if (ce->visible && bbr_wide_kind(c, "tutorial_gameplay23")) bbr_wide_tutorial(ctx, c, &w, -1);
		else if (bbr_wide_kind(c, "s_shop12"))
		{
			const int shown = bbr_wide_move(ctx, c, &w, right, 1);
			bbr_wide_right = shown && ce->visible && ce->alpha_fixed8 != 0;
			if (ce->visible) bbr_wide_tutorial(ctx, c, &w, 0);
		}
		else if (bbr_wide_right && ce->visible && ce->alpha_fixed8 != 0 && !bbr_wide_kind(c, "transitionClip2"))
		{
			Rect r = { 0, 0, 0, 0, 0 };   // a popup over the shop: the bell beside it is not to be clicked
			bounds_with_transform(ctx, c, &w, &r);
			if (r.valid && r.xmin < 0.3 * sw && r.xmax > 0.7 * sw && r.ymin < 0.3 * sh && r.ymax > 0.7 * sh) bbr_wide_right = 0;
		}
	}
}

static void bbr_wide_look(Avm2Context* ctx)
{
	char why[96];
	Avm2Object* level = NULL;
	Avm2Object* ui = NULL;
	Avm2Object* hud = NULL;
	Mat id = mat_identity(), ui_world = mat_identity(), hud_world = mat_identity();
	bbr_wide_fly = 0;
	bbr_wide_parked_n = 0;
	bbr_wide_face = NULL;
	bbr_wide_right = 0;
	if (ctx->stage != NULL) bbr_wide_find(ctx, ctx->stage, &id, 0, &level, &ui, &ui_world);
	if (ui != NULL) bbr_wide_edges(ctx, ui, &ui_world); else bbr_wide_moved_n = 0;
	Avm2Object* held = level != NULL && ui != NULL ? bbr_wide_sort(ctx, ui, &ui_world, &hud, &hud_world) : NULL;
	if (level == NULL || ui == NULL) snprintf(why, sizeof(why), level == NULL ? "no level" : "no InterfaceMain");
	else if (held != NULL)
	{
		const Avm2DisplayObjectExt* he = avm2_display_ext_of(ctx, held);
		snprintf(why, sizeof(why), "covered by %.60s", he->name != NULL && he->name->utf8 != NULL ? he->name->utf8 : "?");
		bbr_wide_parked_n = 0;
	}
	else
	{
		if (hud != NULL) (void) bbr_wide_sort(ctx, hud, &hud_world, NULL, NULL);
		bbr_wide_fly = 1;
		snprintf(why, sizeof(why), "flying");
	}
	if (ui != NULL) bbr_wide_find_face(ctx, ui, &ui_world);
	if (ui != NULL && !bbr_wide_fly)
	{
		bbr_wide_parked_n = 0;
		bbr_wide_park(ctx, ui, &ui_world, 0, NULL);
	}
	else if (ui == NULL && ctx->stage != NULL)
	{
		bbr_wide_park(ctx, ctx->stage, &id, 0, "adBox");   // the intro's advert
		extern int bbr_bar_waits(void);
		if (bbr_bar_waits()) bbr_wide_park(ctx, ctx->stage, &id, 0, "bar");   // its loading bar, before it slides in
		bbr_wide_park(ctx, ctx->stage, &id, 0, "bb_playgame");   // its PLAY GAME button, waiting left of the stage
	}
	if (bbr_wide_on() > 1)
	{
		static char last[96];
		if (strcmp(last, why) != 0) { memcpy(last, why, sizeof(last)); fprintf(stderr, "wide: %s, %d parked\n", why, bbr_wide_parked_n); }
	}
}

// Before the pass opens: the squeezed matrix, by the picture's shape.
static void bbr_wide_before(Avm2Context* ctx)
{
	SWFAppContext* app = ctx->app;
	if (!bbr_wide_on() || app->stage_to_ndc == NULL) return;
	if (app->stage_to_ndc != bbr_wide_ndc) bbr_wide_base = app->stage_to_ndc;
	const double vw = app->render_width > 0 ? (double) app->render_width : (double) app->width;
	const double vh = app->render_height > 0 ? (double) app->render_height : (double) app->height;
	const float k = (float) ((double) app->width * vh / ((double) app->height * vw));
	memcpy(bbr_wide_ndc, bbr_wide_base, sizeof(bbr_wide_ndc));
	if (k < 0.999f) for (int i = 0; i < 16; i += 4) bbr_wide_ndc[i] *= k;
	app->stage_to_ndc = bbr_wide_ndc;
	context->stage_to_ndc = bbr_wide_ndc;
	bbr_wide_look(ctx);
}

// Just before the transition is drawn: it is enlarged about the stage's centre.
static Mat bbr_wide_face_big(Avm2Context* ctx, const Mat* of)
{
	const Mat s = { BBR_FACE_SCALE, 0, 0, BBR_FACE_SCALE,
		(1.0 - BBR_FACE_SCALE) * ctx->app->width * 10.0, (1.0 - BBR_FACE_SCALE) * ctx->app->height * 10.0 };
	return mat_mul(&s, of);
}
static Mat bbr_wide_face_place(Avm2Context* ctx, const Mat* parent)
{
	bbr_wide_face = NULL;   // once in a picture
	return bbr_wide_face_big(ctx, parent);
}

// A shape is about to be drawn at w. One that fills a screen is widened here. 0: do not draw it.
static int bbr_wide_shape(Avm2Context* ctx, Avm2Object* obj, const Avm2DisplayObjectExt* ext, Mat* w, double alpha)
{
	if (g_avm2_mask_capture != 0 || !bbr_wide_on()) return 1;
	const int kind = bbr_wide_kind_of(ext);
	if (kind == 0) return 1;
	if (kind == BBR_W_HIDE) return 0;
	if (kind == BBR_W_FACE) { *w = bbr_wide_face_big(ctx, w); return 1; }
	if (w->b != 0.0 || w->c != 0.0 || w->a == 0.0) return 1;
	const Rect b = display_bounds(ctx, obj, 0);
	const double sw = ctx->app->width * 20.0, sh = ctx->app->height * 20.0;
	const double p = w->a * b.xmin + w->tx, q = w->a * b.xmax + w->tx;
	const double x0 = p < q ? p : q, x1 = p < q ? q : p;
	const double y0 = w->d * b.ymin + w->ty, y1 = w->d * b.ymax + w->ty;
	const double wide = sw + 152.0 * 20.0, cx = (x0 + x1) / 2.0;   // 853.3 is seen; the rest is slack
	if (!b.valid || x1 - x0 < 0.95 * sw || fabs(y1 - y0) < 0.9 * sh) return 1;   // used small somewhere else
	double k = 1.0, about = cx;
	switch (kind)
	{
	case BBR_W_STRETCH:
		if (x1 - x0 < wide) { k = wide / (x1 - x0); break; }
		return 1;
	case BBR_W_PAGE:   // white paper under the page, which then covers its middle
		renderer_draw_rect(context, (float) (cx - wide / 2.0), (float) y0, (float) wide, (float) (y1 - y0), 1, 1, 1, (float) alpha, 0, 0);
		return 1;
	case BBR_W_TITLE:
	{
		const double ky = 1.10, top = w->ty + w->d * 60.0 * 20.0;
		about = w->tx + w->a * sw / 2.0;
		k = 1.21;
		w->d *= ky;
		w->ty = top + (w->ty - top) * ky;
		break;
	}
	case BBR_W_HOLE40:
	case BBR_W_HOLE50:   // stretching would move the hole, so the same dark is put beside it
	{
		const float a = (float) (alpha * (kind == BBR_W_HOLE40 ? 102.0 : 127.0) / 255.0), side = (float) (180.0 * 20.0);
		const double by = kind == BBR_W_HOLE50 ? -bbr_wide_extra(ctx) * 20.0 : 0.0;   // the rockets have moved
		// Both seams on whole pixels: two smooth edges in one pixel left a light or a dark line there.
		double l = x0 + by, r = x1 + by;
		const float* m = ctx->app->stage_to_ndc;
		const double px = m != NULL ? m[0] * 0.5 * context->width : 0.0, from = m != NULL ? (m[12] + 1.0) * 0.5 * context->width : 0.0;
		if (px > 0.0)
		{
			l = (nearbyint(l * px + from) - from) / px;
			r = (nearbyint(r * px + from) - from) / px;
		}
		const double fit = (r - l) / (x1 - x0);
		w->tx = l + (w->tx - x0) * fit;
		w->a *= fit;
		renderer_draw_rect(context, (float) l - side, (float) y0, side, (float) (y1 - y0), 0, 0, 0, a, 0, 0);
		renderer_draw_rect(context, (float) r, (float) y0, side, (float) (y1 - y0), 0, 0, 0, a, 0, 0);
		return 1;
	}
	case BBR_W_ENDING:   // wider than the stage and panned: only an edge that would show is moved out
	{
		if (x0 > 0.0 || x1 < sw) return 1;
		const double l = x0 < -70.0 * 20.0 ? x0 : -70.0 * 20.0, r = x1 > sw + 70.0 * 20.0 ? x1 : sw + 70.0 * 20.0;
		k = (r - l) / (x1 - x0);
		w->tx = l + (w->tx - x0) * k;
		w->a *= k;
		return 1;
	}
	}
	w->a *= k;
	w->tx = about + (w->tx - about) * k;
	return 1;
}

// The rocket tutorial's gummy is about to be drawn: in that tutorial only, the shop's head takes its place, at the
// same size and centre. 1 = `ext` holds the shop's drawing until bbr_gummy_back.
static Avm2DisplayObjectExt bbr_gummy_shop;   // only what resolve_shape_geom fills in is used
static uint32_t bbr_gummy_was[2];
static int bbr_gummy_swap(Avm2Context* ctx, Avm2DisplayObjectExt* ext, Mat* w)
{
	if (bbr_gummy_at == 0 || ext->shape_vert_offset + 1 != bbr_gummy_at) return 0;
	int up = 0;
	for (const Avm2Object* p = ext->parent; ; up++)
	{
		const Avm2DisplayObjectExt* pe = p != NULL && up < 6 ? avm2_display_ext_of(ctx, (Avm2Object*) p) : NULL;
		if (pe == NULL) return 0;
		if (bbr_wide_kind(p, "tutorial_rocketslam_symb_131")) break;
		p = pe->parent;
	}
	if (bbr_gummy_shop.shape_vert_count == 0) resolve_shape_geom(&bbr_gummy_shop, BBR_GUMMY_SHOP);
	if (bbr_gummy_shop.shape_vert_count == 0) return 0;
	// 1444 is 0..39.55 x 0..34.05, 1774 is -23.25..22.3 x -18.85..20.35
	const double k = 39.55 / 45.55;
	const Mat fit = { k, 0, 0, k, (19.775 + 0.475 * k) * 20.0, (17.025 - 0.75 * k) * 20.0 };
	*w = mat_mul(w, &fit);
	bbr_gummy_was[0] = ext->shape_vert_offset;
	bbr_gummy_was[1] = ext->shape_vert_count;
	ext->shape_vert_offset = bbr_gummy_shop.shape_vert_offset;
	ext->shape_vert_count = bbr_gummy_shop.shape_vert_count;
	return 1;
}
static void bbr_gummy_back(Avm2DisplayObjectExt* ext)
{
	ext->shape_vert_offset = bbr_gummy_was[0];
	ext->shape_vert_count = bbr_gummy_was[1];
}

'''

def apply(rel, text):
    name = rel.replace("\\", "/").split("/")[-1]
    if name not in FILES or "bbr_wide_on" in text:
        return text
    # the mouse: the runtime adds the matrix's origin to each event; the port already hands in stage places
    head = "static void live_mouse_origin(Avm2Context* ctx, Avm2InputEvent* ev)\n{\n\tconst float* m = ctx->app != NULL ? ctx->app->stage_to_ndc : NULL;\n"
    once(text, head)
    text = text.replace(head, EARLY + head + "\tif (m == bbr_wide_ndc) m = bbr_wide_base;\n")
    hidden = "\tif (!ext->is_stage && !ext->visible && g_avm2_mask_capture == 0) return;\n"
    text = put(text, hidden, hidden + "\tif (bbr_wide_parked_n > 0 && g_avm2_mask_capture == 0 && bbr_wide_is_parked(obj)) return;\n"
                             "\tMat bbr_face_world;\n"
                             "\tif (obj == bbr_wide_face && g_avm2_mask_capture == 0)\n"
                             "\t{ bbr_face_world = bbr_wide_face_place(ctx, parent_world); parent_world = &bbr_face_world; }\n")
    # the one device rect worked out without the matrix: a colour filter's bounds
    cm = ("\trenderer_set_cm_bias_rect(context,\n"
          "\t\t(int) floor(acc.xmin / 20.0 * vs - grow + 1e-6),\n"
          "\t\t(int) floor(acc.ymin / 20.0 * vs - grow + 1e-6),\n"
          "\t\t(int) floor(acc.xmax / 20.0 * vs + grow + 1e-6),\n")
    once(text, cm)
    text = text.replace(cm, "\tconst double dx = bbr_wide_on() && ctx->app->stage_to_ndc == bbr_wide_ndc && bbr_wide_base != NULL\n"
                            "\t\t? (bbr_wide_ndc[12] - bbr_wide_base[12]) * 0.5 * context->width : 0.0;   // where the stage starts\n"
                            + cm.replace("acc.xmin / 20.0 * vs", "acc.xmin / 20.0 * vs + dx").replace("acc.xmax / 20.0 * vs", "acc.xmax / 20.0 * vs + dx"))
    geom = "static void resolve_shape_geom(Avm2DisplayObjectExt* ext, uint16_t char_id)\n{\n"
    text = put(text, geom, KINDS + geom)
    done = "\t\text->is_morph_shape = 0;\n\t\text->morph_end_offset = 0;\n\t}\n}\n"
    text = put(text, done, done[:-2] + "\tbbr_wide_note(char_id, ext);\n}\n")
    for test, call in (("ext->is_morph_shape && ext->shape_vert_count > 0", "avm2_render_morph"), ("ext->shape_vert_count > 0", "avm2_render_shape")):
        text = put(text, f"\telse if ({test})\n\t\t{call}(ctx, obj, &draw_world, alpha);\n",
                   f"\telse if ({test})\n\t{{\n\t\tMat bbr_w = draw_world;\n"
                   + ("\t\tconst int bbr_g = bbr_gummy_swap(ctx, ext, &bbr_w);\n" if call == "avm2_render_shape" else "") +
                   f"\t\tif (bbr_wide_shape(ctx, obj, ext, &bbr_w, alpha)) {call}(ctx, obj, &bbr_w, alpha);\n"
                   + ("\t\tif (bbr_g) bbr_gummy_back(ext);\n" if call == "avm2_render_shape" else "") + "\t}\n")
    walk = "static void avm2_render_walk(Avm2Context* ctx)\n{\n\trenderer_open_pass(context);\n"
    return put(text, walk, WALK + walk.replace("\trenderer_open_pass", "\tbbr_wide_before(ctx);\n\trenderer_open_pass"))
