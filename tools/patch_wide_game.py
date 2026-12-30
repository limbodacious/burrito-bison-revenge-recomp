"""Widescreen (BBR_WIDE=1), two places where the game assumes a picture 720 wide. The 16:9 picture shows
66.7 more stage units on each side; normal width runs as before.
- apply_game(patch), generated C of visual/ScrollingLayer.as:
  * onParallaxChange puts the arena's middle layer ("midLayer") at stage x 0: now -80;
  * scroll() holds the still backdrop (yOnly, 1008 wide from stage x 0) there: now -70, to 938.
- apply(rel, text), avm2_display.c, drawing only: MainChar runs off to the left (he is mirrored) at the end
  of "prepareForScavenge" (frames 335-373, then it stops) and of "finishedAnim" (839-877), and both end
  visible. Over those frames the picture of him is moved left until his last pose is 10 units beyond the
  wide picture; it stays there while he is held on the last frame. Order with patch_wide.py does not matter."""

FILES = ["avm2_display.c"]
TAG = "BBR-WIDEGAME"

def apply_game(patch):
    patch("RecompiledABC/abc95_methods.c", [
        ("\t// 200: PushInt 0\n\tstk[sp++] = avm2_integer(0);\n",
         "\t// 200: PushInt 0\n\textern int bbr_wide_on(void);\n"
         "\tstk[sp++] = avm2_integer(bbr_wide_on() ? -80 : 0);   // " + TAG + "\n"),
        ("\t// 90: Add\n\tsp--; stk[sp - 1] = avm2_op_add_fast(act, stk[sp - 1], stk[sp]);\n",
         "\t// 90: Add\n\tsp--; stk[sp - 1] = avm2_op_add_fast(act, stk[sp - 1], stk[sp]);\n"
         "\t{ extern int bbr_wide_on(void);   // " + TAG + "\n"
         "\t  if (bbr_wide_on()) stk[sp - 1] = avm2_number(avm2_to_number_fast(act->ctx, stk[sp - 1]) - 70.0); }\n"),
    ], TAG)

# bbr_wide_aspect() is 16:9 only when widescreen is on. The other name must not appear here: patch_wide.py
# takes it in avm2_display.c to mean that it has run already.
RUN = r'''// --- BBR-WIDEGAME (tools/patch_wide_game.py) ------------------------------
extern float bbr_wide_aspect(void);
static void bbr_widegame_run(Avm2Context* ctx, Avm2Object* obj, const Avm2DisplayObjectExt* ext, Mat* world)
{
	const int f = (int) ext->current_frame;
	const int gate = f >= 335 && f <= 373;   // the run that ends at the gate, or by landing dead
	if ((!gate && (f < 839 || f > 878)) || bbr_wide_aspect() < 1.6f || world->a >= 0.0) return;
	const Avm2Class* c = obj->cls;
	while (c != NULL && (c->name.name == NULL || !bbr_named(c, "MainChar"))) c = c->super_class;
	if (c == NULL) return;
	// the last pose starts this many units along his own x, which points left: its right edge on the stage
	const double right = world->tx + world->a * (gate ? 654.0 : 667.0) * 20.0;
	const double edge = -(ctx->app->height * 16.0 / 9.0 - ctx->app->width) / 2.0 * 20.0;
	const double need = right - (edge - 10.0 * 20.0);
	const double t = gate ? (f - 334) / 39.0 : f >= 877 ? 1.0 : (f - 838) / 39.0;
	if (need > 0.0) world->tx -= need * t;
}

'''

def apply(rel, text):
    if rel.replace("\\", "/").split("/")[-1] not in FILES or TAG in text:
        return text
    def put(t, what, new):
        assert t.count(what) == 1, f"patch_wide_game: {t.count(what)} of {what[:70]!r}"
        return t.replace(what, new)
    head = ("static void avm2_render_node(Avm2Context* ctx, Avm2Object* obj,\n"
            "                             const Mat* parent_world, double parent_alpha,\n"
            "                             const Avm2Cx* parent_cx)\n{\n")
    text = put(text, head, RUN + head)
    at = "\telse\n\t\tworld = mat_mul(parent_world, &local);\n\t// s29 w2-lowq-tsnap"
    return put(text, at, "\telse\n\t{\n\t\tworld = mat_mul(parent_world, &local);\n"
                         "\t\tif (!flat_root) bbr_widegame_run(ctx, obj, ext, &world);   // " + TAG + "\n"
                         "\t}\n\t// s29 w2-lowq-tsnap")
