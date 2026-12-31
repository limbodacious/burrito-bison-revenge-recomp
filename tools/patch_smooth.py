"""Smooth drawing (winport/win_smooth.c): the game still steps 45 times a second, and between two steps the
picture is drawn again as often as the screen shows one. This file only puts the hooks into the runtime.
tools/patch_win.py calls apply(rel, text) on every file it patches, after its own steps.

It is off unless BBR_SMOOTH=1 or auto.

BBR_SPEED (game_speed in settings.ini), 50 to 100: the game's speed in percent. Each step gets a longer time,
so everything slows together: 45 steps a second at 100, 40.5 at 90. No step is changed."""

STEPS = {
    # the drawing and the event poll of avm2_render_present, each on its own
    "src/avm2/avm2_display.c": [
        ("int avm2_render_present(Avm2Context* ctx)\n{\n",
         """int bbr_smooth_ready(void) { return context != NULL && context->renderer_ok; }
void bbr_smooth_walk(Avm2Context* ctx) { avm2_render_walk(ctx); }
int bbr_smooth_poll(Avm2Context* ctx) { return renderer_poll(ctx->app); }

int avm2_render_present(Avm2Context* ctx)
{
"""),
    ],
    # the frame loop: hand it the picture, and the time it would sleep until the next step
    "src/avm2/avm2_main.c": [
        ("\t\tdouble frame_budget_ms = 1000.0 / fps;\n",
         """		double frame_budget_ms = 1000.0 / fps;
		{ const char* e = getenv("BBR_SPEED");   // the game's speed in percent
		  const int percent = e != NULL ? atoi(e) : 100;
		  if (percent >= 50 && percent < 100) frame_budget_ms = frame_budget_ms * 100.0 / percent; }
"""),
        ("int close = avm2_render_present(ctx);\n",
         "extern int bbr_smooth_present(Avm2Context*);\n\t\t\t\t\tint close = bbr_smooth_present(ctx);\n"),
        ("\t\t\tnext_due_ms += frame_budget_ms;\n",
         """			next_due_ms += frame_budget_ms;
			if (!uncapped)
			{
				extern void bbr_smooth_wait(Avm2Context*, double, double);
				bbr_smooth_wait(ctx, next_due_ms, frame_budget_ms);
				now_ms = emscripten_get_now();
			}
"""),
        # with keep_speed the time a late step lost is made up, unless it is a long stop
        ("if (remain_ms < -frame_budget_ms) next_due_ms = now_ms;",
         "extern int bbr_skip_on(void);\n\t\t\t\t\tif (remain_ms < -frame_budget_ms * (bbr_skip_on() ? 4.0 : 1.0)) next_due_ms = now_ms;"),
    ],
}

def apply(rel, text):
    for old, new in STEPS.get(rel, []):
        assert text.count(old) == 1, f"{rel}: {text.count(old)} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
