"""Sharper moving pictures (sharp_art; BBR_BAKE=<dots per unit> sets the density by hand, 1 = as before). The game
turns the enemies, coins and bills into bitmaps at stage size (Bitmapifier), and fullscreen then blows those up.
- apply_game(patch), generated C:
  * Bitmapifier.bitmapize (abc80) draws each picture with as many dots as the largest screen shows;
  * Avatar.ffUpdateClip (abc84) shows it that much smaller, smoothed. The game's own x and y come first,
    from the full scale, so place and size on the stage stay the same.
  * ScrollingPane (abc196) makes no picture of the walls, stands and ground: they are drawn from their shapes,
    sharp at any size (bbr_bake_live). The pieces lie 3 units over each other (bbr_bake_piece, bbr_bake_lap;
    ScrollingLayer, abc95) and the ground's two ends are at the same heights (bbr_ground_ends), so that no seam shows.
  * The best-distance pole (1249, up to 2716 high) and the roadside things (1245) are live clips that lie on top of
    their own picture. That picture is only a 2 x 2 corner (bbr_bake_hidden): 14 MB less at stage size, and no fringe.
- apply(rel, text), avm2_bitmap.c: how dense the pictures are. One density for all of them, chosen at the first one:
  the largest screen's height / 480, never under 2.25 (1920x1080). Each class is made once, so all of them together
  are known: BAKE_ALL. If they would not fit in a 16th of the PC's memory (256 MB to 1 GB), ALL get a little fewer
  dots and stderr says so; no picture falls back to stage size because others came first. 2.25 always fits.
  tools/art_check.py measures BAKE_ALL again from game.swf and reads BBR_BAKE_LOG=1.
The density stays with its picture, as eighths in the BitmapData's "transparency" (every reader only asks
whether it is 0; 1 = an ordinary picture)."""

FILES = ["avm2_bitmap.c"]
TAG = "BBR-BAKE"
LAYER = "RecompiledABC/abc95_methods.c"   # ScrollingLayer

def doubled(text):
    """BBR-LAP rewrites every line of LAYER that has TAG. Both in it: an older version laid the overlap in twice."""
    return TAG in text and "BBR-LAP" in text

NEW_BITMAP = "\t// 14: ConstructProp mn[21] flash.display::BitmapData, args=4\n"
KEEP_BITMAP = "\t// 16: SetLocal r3\n\tloc[3] = stk[--sp];\n\t// 17: FindPropStrict mn[24] flash.geom::Matrix\n"
SCALE = "\t// 35: CallProperty mn[30] scale, args=2\n"
SHOW = ("\t// 52: InitProperty mn[39] bitmapData\n"
        "\tsp -= 2; avm2_op_initproperty(act, stk[sp], 39, stk[sp + 1]);\n")

def apply_game(patch):
    patch("RecompiledABC/abc80_methods.c", [
        (NEW_BITMAP,
         "\textern double bbr_bake_pick(double*, double*);   // " + TAG + "\n"
         "\textern void bbr_bake_mark(Avm2Context*, Avm2Value, double);\n"
         "\tdouble bake_w = avm2_to_number_fast(act->ctx, stk[sp - 4]), bake_h = avm2_to_number_fast(act->ctx, stk[sp - 3]);\n"
         "\tconst double bake = bbr_bake_pick(&bake_w, &bake_h);\n"
         "\tif (bake != 1.0) { stk[sp - 4] = avm2_number(bake_w); stk[sp - 3] = avm2_number(bake_h); }\n" + NEW_BITMAP),
        (KEEP_BITMAP, KEEP_BITMAP.replace("[--sp];\n", "[--sp];\n\tbbr_bake_mark(act->ctx, loc[3], bake);\n")),
        (SCALE,
         "\tif (bake != 1.0)\n\t{\n"
         "\t\tstk[sp - 2] = avm2_number(avm2_to_number_fast(act->ctx, stk[sp - 2]) * bake);\n"
         "\t\tstk[sp - 1] = avm2_number(avm2_to_number_fast(act->ctx, stk[sp - 1]) * bake);\n\t}\n" + SCALE),
    ], TAG)
    patch("RecompiledABC/abc84_methods.c", [
        (SHOW, SHOW +
         "\t{ extern double bbr_bake_show(Avm2Context*, Avm2Value);   // " + TAG + "\n"
         "\t  static Avm2InlineCache bake_x, bake_y;\n"
         "\t  const double bake = bbr_bake_show(act->ctx, loc[0]);\n"
         "\t  if (bake != 1.0)\n\t  {\n"
         "\t\tconst double sx = avm2_to_number_fast(act->ctx, avm2_op_getproperty_static_ic(act, loc[0], 35, &bake_x));\n"
         "\t\tconst double sy = avm2_to_number_fast(act->ctx, avm2_op_getproperty_static_ic(act, loc[0], 36, &bake_y));\n"
         "\t\tavm2_op_initproperty(act, loc[0], 35, avm2_number(sx / bake));\n"
         "\t\tavm2_op_initproperty(act, loc[0], 36, avm2_number(sy / bake));\n\t  } }\n"),
    ], TAG)
    patch("RecompiledABC/abc80_methods.c", [
        ("\tconst double bake = bbr_bake_pick(&bake_w, &bake_h);\n",
         "\textern void bbr_bake_hidden(Avm2Context*, Avm2Value, double*, double*);   // BBR-HIDDEN\n"
         "\tbbr_bake_hidden(act->ctx, loc[1], &bake_w, &bake_h);\n"
         "\tconst double bake = bbr_bake_pick(&bake_w, &bake_h);\n"),
    ], "BBR-HIDDEN")
    STOP = "\t// 14: FindPropStrict mn[13] stop\n"   # ScrollingPane.initAvatar
    GONE = "\tsp -= 2; avm2_op_initproperty(act, stk[sp], 10, stk[sp + 1]);\n\t// 13: FindPropStrict mn[2] parent\n"
    patch("RecompiledABC/abc196_methods.c", [
        ('// method[2] "" (body 2)\n', 'extern int bbr_bake_live(void);\nextern void bbr_bake_piece(Avm2Context*, Avm2Value);\n// method[2] "" (body 2)\n'),
        ("\t// 3: FindPropStrict mn[9] display.avatarizer::Avatar\n",
         "\tif (bbr_bake_live()) { bbr_bake_piece(act->ctx, stk[--sp]); goto bake_live; }   // " + TAG + "\n"
         "\t// 3: FindPropStrict mn[9] display.avatarizer::Avatar\n"),
        (STOP, "bake_live:;\n" + STOP),
        ("\t// 5: IfFalse -> 22\n",                 # destroy: no Avatar, but the piece itself still has to go
         "\tif (!avm2_to_boolean_fast(stk[sp - 1]) && bbr_bake_live()) { sp--; goto bake_gone; }\n\t// 5: IfFalse -> 22\n"),
        (GONE, GONE.replace("\t// 13", "bake_gone:;\n\t// 13")),
    ], TAG)
    # ScrollingLayer.onParallaxChange lays the pieces edge to edge, which shows as a thin light line when they
    # are drawn from their shapes. One unit of overlap, as the game's own scroll() does (width - 1).
    lap = "\tif (bbr_bake_live()) stk[sp - 1] = avm2_number(avm2_to_number_fast(act->ctx, stk[sp - 1]) - 1.0);   // " + TAG + "\n"
    patch(LAYER, [
        ("\t// 86: Add\n", "\textern int bbr_bake_live(void);\n" + lap + "\t// 86: Add\n"),
        ("\t// 214: Add\n", lap + "\t// 214: Add\n"),
    ], TAG, later=["BBR-LAP"])   # which rewrites both lines, tag and all
    # The ground's paints end raggedly, up to 1.5 units short of the piece's own end: one unit of overlap left gaps
    # in it at every join. It gets 4, about what the artists gave its first two pieces (3.8). The game's own scroll()
    # moves the left piece once the right one ends at 820; the narrowest ground (860) then starts at -40, and
    # widescreen shows from -67: there it waits until 790 (787 is the last that is seen).
    laid = lap.split("   //")[0]
    more = laid.replace("- 1.0", "- bbr_bake_lap(act->ctx, loc[0])") + "   // BBR-LAP\n"
    patch(LAYER, [
        ("\textern int bbr_bake_live(void);\n" + lap + "\t// 86: Add\n",
         "\textern int bbr_bake_live(void);\n\textern double bbr_bake_lap(Avm2Context*, Avm2Value);\n" + more + "\t// 86: Add\n"),
        (lap + "\t// 214: Add\n", more + "\t// 214: Add\n"),
        ("\t// 57: PushInt 100\n\tstk[sp++] = avm2_integer(100);\n",
         "\textern int bbr_wide_on(void);\n\textern double bbr_bake_lap(Avm2Context*, Avm2Value);\n"
         "\t// 57: PushInt 100\n\tstk[sp++] = avm2_integer(bbr_wide_on() && bbr_bake_lap(act->ctx, loc[0]) > 1.0 ? 70 : 100);\n"),
        ("\t// 71: PushInt 1\n\tstk[sp++] = avm2_integer(1);\n\t// 72: Subtract\n",
         "\t// 71: PushInt 1\n\tstk[sp++] = avm2_number(bbr_bake_lap(act->ctx, loc[0]));\n\t// 72: Subtract\n"),
    ], "BBR-LAP")
    # Every layer needs the overlap: each end fades over two screen pixels, and with one unit the sky came through
    # (little blue bars in the clouds). Waiting until 790 stays the ground's alone.
    patch(LAYER, [
        ("\textern double bbr_bake_lap(Avm2Context*, Avm2Value);\n\t// 57: PushInt 100\n\tstk[sp++] = avm2_integer(bbr_wide_on() && bbr_bake_lap(act->ctx, loc[0]) > 1.0 ? 70 : 100);\n",
         "\textern int bbr_bake_ground(Avm2Context*, Avm2Value);   // BBR-GROUND\n\t// 57: PushInt 100\n\tstk[sp++] = avm2_integer(bbr_wide_on() && bbr_bake_ground(act->ctx, loc[0]) ? 70 : 100);\n"),
        ("\t// 71: PushInt 1\n", "\textern double bbr_bake_lap(Avm2Context*, Avm2Value);\n\t// 71: PushInt 1\n"),
    ], "BBR-GROUND")

RUN = r'''// --- BBR-BAKE (tools/patch_bake.py) ---------------------------------------
// By hand: SDL's header does not go with swf.h, which makes macros of memcpy and memmove.
typedef struct { int x, y, w, h; } BakeRect;
extern uint32_t* SDL_GetDisplays(int*);
extern _Bool SDL_GetDisplayBounds(uint32_t, BakeRect*);
extern int SDL_GetSystemRAM(void);
extern void SDL_free(void*);
#define BAKE_LEAST 2.25    // 1920x1080, also when only a smaller screen is there now
#define BAKE_ALL 44.0      // MB of all pictures at stage size (tools/art_check.py measures it)
#define BAKE_SIDE 8000.0   // graphics chips take 8192
// The most dots per stage unit that any screen here can show.
static double bake_need(void)
{
	extern int bbr_wide_on(void);
	double need = BAKE_LEAST;
	int n = 0;
	uint32_t* all = SDL_GetDisplays(&n);
	for (int i = 0; all != NULL && i < n; i++)
	{
		BakeRect b;
		if (!SDL_GetDisplayBounds(all[i], &b)) continue;
		const double high = b.h / 480.0, wide = b.w / 720.0;
		const double k = bbr_wide_on() || high < wide ? high : wide;
		if (k > need) need = k;
	}
	SDL_free(all);
	return ceil(need * 8.0) / 8.0;
}
static double bake_want(void)
{
	static double want = 0;
	if (want == 0)
	{
		const char* e = getenv("BBR_BAKE"), * art = getenv("BBR_ART"), * low = getenv("BBR_LOWMEM");
		const int off = art != NULL && *art == '0';
		if (off) want = 1.0;
		else if (e != NULL && *e)
		{
			want = floor(atof(e) * 8.0) / 8.0;
			if (!(want >= 1.0)) want = 1.0;
			if (want > 8.0) want = 8.0;
		}
		else
		{
			const double need = bake_need();
			double room = SDL_GetSystemRAM() / 16.0;   // MB
			if (room > 1024.0) room = 1024.0;
			if (room < 256.0 || (low != NULL && *low == '1')) room = 256.0;
			want = need;
			while (want > BAKE_LEAST && BAKE_ALL * (want * want - 1.0) > room) want -= 0.125;
			if (want < need || getenv("BBR_BAKE_LOG")) fprintf(stderr, "[bake] screen needs %.3f, pictures get %.3f, room %.0f MB\n", need, want, room);
		}
	}
	return want;
}
// 1 = the walls, stands and ground are drawn from their shapes at every step, no picture made (BBR_LIVE=0: pictures).
int bbr_bake_live(void)
{
	static int live = -1;
	if (live < 0) { const char* e = getenv("BBR_LIVE"); live = bake_want() > 1.0 && !(e != NULL && *e == '0'); }
	return live;
}
// The level file places the first pieces edge to edge: one unit wider, and the second one (past 500) 2 to the left.
// Not the ground (sprite 867), which overlaps by 3.8 there.
void bbr_bake_piece(Avm2Context* ctx, Avm2Value pane)
{
	const double w = avm2_coerce_to_number(ctx, avm2_get_public_property(ctx, pane, "width", 5, NULL));
	if (w > 1.0) avm2_set_public_property(ctx, pane, "width", 5, avm2_number(w + 1.0));
	const Avm2DisplayObjectExt* ext = pane.kind == AVM2_VALUE_OBJECT ? avm2_display_ext_of(ctx, pane.u.obj) : NULL;
	const double x = avm2_coerce_to_number(ctx, avm2_get_public_property(ctx, pane, "x", 1, NULL));
	if (ext != NULL && ext->char_id != 867 && x > 500.0) avm2_set_public_property(ctx, pane, "x", 1, avm2_number(x - 2.0));
}
// 1 = this layer is the ground (sprite 868).
int bbr_bake_ground(Avm2Context* ctx, Avm2Value layer)
{
	const Avm2DisplayObjectExt* ext = bbr_bake_live() && layer.kind == AVM2_VALUE_OBJECT ? avm2_display_ext_of(ctx, layer.u.obj) : NULL;
	return ext != NULL && ext->char_id == 868;
}
// How far a layer's pieces lie over each other: up to 1 unit of ragged paint and two soft edges of a screen pixel.
// The safe's middle layer is only 86 wide: as it was.
double bbr_bake_lap(Avm2Context* ctx, Avm2Value layer)
{
	return bbr_bake_live() && avm2_coerce_to_number(ctx, avm2_get_public_property(ctx, layer, "width", 5, NULL)) > 800.0 ? 3.0 : 1.0;
}
// Where the ground repeats, its lines met up to 2.4 units apart: a step in the outline and the bands under it. The
// left end's points go to the height the right end has. First row of the shape's path, rows, x, y, new y (twips).
__attribute__((constructor)) static void bbr_ground_ends(void)
{
	extern float path_data[][3];
	static const int32_t to[][5] = {
		{966205,6162,0,3719,3722}, {966205,6162,0,3731,3758}, {966205,6162,81,3740,3759}, {966205,6162,0,4247,4200},
		{966205,6162,1,4247,4200},                                   // 861, the arena
		{972367,1820,10,4061,4080},                                  // 862, the sweet desert
		{974187,321,68,3685,3704}, {974187,321,0,3986,3996},         // 863, the gummy forest
		{977312,508,0,3982,3992},                                    // 866, the safe
	};
	const char* off = getenv("BBR_ENDS");
	if (off != NULL && *off == '0') return;
	for (size_t i = 0; i < sizeof(to) / sizeof(to[0]); i++)
		for (int r = to[i][0]; r < to[i][0] + to[i][1]; r++)
			if (path_data[r][0] >= 2.0f && path_data[r][1] == (float) to[i][2] && path_data[r][2] == (float) to[i][3]) path_data[r][2] = (float) to[i][4];
	// Two grounds are two copies side by side in one shape, which only touch: a light line stood in the middle of the
	// arena's ground. The first copy goes 2 units under the second, and the second starts at the first one's heights.
	static const int32_t twice[][3] = { {966205,6162,13460}, {977312,508,8600} };   // first row, rows, where they meet
	static const int32_t meet[][3] = { {0,3719,3722}, {0,3731,3759}, {0,4247,4200}, {1,3982,3991} };
	for (int i = 0; i < 2; i++)
		for (int r = twice[i][0], layer = 0; r < twice[i][0] + twice[i][1]; r++)
		{
			float* p = path_data[r];
			if (p[0] == 6.0f) layer++;
			if (p[0] < 2.0f || p[0] == 6.0f) continue;
			if (layer == 2 && p[2] == 5627.0f) p[2] -= 40.0f;   // the plain strip below the arena's two copies
			if (p[1] < (float) (twice[i][2] - 2) || p[1] > (float) (twice[i][2] + 1)) continue;
			if (layer == 0) p[1] += 40.0f;
			else for (int k = 0; k < 4; k++) if (meet[k][0] == i && p[2] == (float) meet[k][1]) p[2] = (float) meet[k][2];
		}
}
// The police card's cop (shape 1454) is drawn as two pieces that meet on one flat line, and the paper shows through it. The
// lower piece (its first 474 rows) goes 0.75 unit up, under the upper one, which is painted later in the same colour.
__attribute__((constructor)) static void bbr_cop_seam(void)
{
	extern float path_data[][3];
	const char* off = getenv("BBR_ENDS");
	if (off != NULL && *off == '0') return;
	for (int r = 1489734; r < 1489734 + 474; r++)
		if (path_data[r][0] >= 2.0f && path_data[r][2] == 3450.0f) path_data[r][2] = 3435.0f;
}
// The best-distance pole and the roadside things stay visible above their own picture: a corner of it is enough.
void bbr_bake_hidden(Avm2Context* ctx, Avm2Value clip, double* w, double* h)
{
	const Avm2DisplayObjectExt* ext = bbr_bake_live() && clip.kind == AVM2_VALUE_OBJECT ? avm2_display_ext_of(ctx, clip.u.obj) : NULL;
	if (ext == NULL || (ext->char_id != 1249 && ext->char_id != 1245)) return;
	if (getenv("BBR_BAKE_LOG")) fprintf(stderr, "[bake] %.0f x %.0f drawn live\n", *w, *h);
	*w = *h = 2.0;
}
// The density for a picture of *w x *h, in eighths; sets the size to make (even, so that it can halve).
double bbr_bake_pick(double* w, double* h)
{
	static double all = 0;
	static int over = 0;
	const double w0 = floor(*w), h0 = floor(*h), side = w0 > h0 ? w0 : h0;
	const double want = bake_want();
	double d = want;
	if (d <= 1.0 || !(w0 >= 1.0) || !(h0 >= 1.0)) return 1.0;
	if (!bbr_bake_live() && side > 1024.0 && d > 1.625) d = 1.625;   // BBR_LIVE=0, a test: walls as pictures
	if (side * d > BAKE_SIDE) d = floor(BAKE_SIDE / side * 8.0) / 8.0;
	if (d < 1.0) d = 1.0;
	if (d < want) fprintf(stderr, "[bake] %.0f x %.0f is too large: %.3f, not %.3f\n", w0, h0, d, want);
	if (d <= 1.0) return 1.0;
	*w = ceil(w0 * d / 2.0) * 2.0; *h = ceil(h0 * d / 2.0) * 2.0;
	all += w0 * h0 * 4.0 / 1048576.0;
	if (all > BAKE_ALL && !over++) fprintf(stderr, "[bake] more pictures than BAKE_ALL, %.0f MB at stage size\n", BAKE_ALL);
	if (getenv("BBR_BAKE_LOG")) fprintf(stderr, "[bake] %.0f x %.0f at %.3f, %.1f MB at stage size so far\n", w0, h0, d, all);
	return d;
}
void bbr_bake_mark(Avm2Context* ctx, Avm2Value picture, double d)
{
	Avm2BitmapDataExt* bd = d == 1.0 ? NULL : avm2_bitmapdata_ext_of(ctx, picture);
	if (bd != NULL) bd->transparency = (uint8_t) (d * 8.0);
}
// Smooths the Avatar and gives the density of the picture it shows now.
double bbr_bake_show(Avm2Context* ctx, Avm2Value avatar)
{
	Avm2DisplayObjectExt* ext = bake_want() > 1.0 && avatar.kind == AVM2_VALUE_OBJECT
		? avm2_display_ext_of(ctx, avatar.u.obj) : NULL;
	if (ext == NULL) return 1.0;
	ext->smoothing = 1;
	if (ext->bitmap_data == NULL) return 1.0;
	const Avm2BitmapDataExt* bd = avm2_bitmapdata_ext_of(ctx, avm2_object_value(ext->bitmap_data));
	return bd != NULL && bd->transparency >= 8 ? bd->transparency / 8.0 : 1.0;
}

'''

def apply(rel, text):
    if rel.replace("\\", "/").split("/")[-1] not in FILES or TAG in text:
        return text
    at = "void avm2_bitmap_wire_bitmap(Avm2Context* ctx, Avm2Class* bitmap_cls)\n{\n"
    assert text.count(at) == 1, f"patch_bake: {text.count(at)} of {at[:70]!r}"
    return text.replace(at, RUN + at)
