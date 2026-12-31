"""Fixes applied to an unpacked game bundle before building. Safe to run again (tools/test_patch_twice.py).
usage: python -I patch_game.py BUNDLE_DIR [--silent]
  always:   ContextMenu.builtInItems exists (Main() reads it and stopped there)
  --silent: SoundManager.createSoundObj returns null (until the sound SWF is built in)
  always:   the shop changes (tools/patch_shop.py; BBR_MONEY_BUTTON=1 at run time undoes them)
Prints the changed files and sets their old .o aside so build.py remakes them."""
import sys, pathlib
B = pathlib.Path(sys.argv[1]).resolve(); silent = "--silent" in sys.argv
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import patch_shop, patch_bake   # -I leaves it off the path
if patch_bake.doubled((B / patch_bake.LAYER).read_text(encoding="utf-8")):   # before anything is written
    sys.exit(f"ERROR {B / patch_bake.LAYER}: patched twice by an older tools/patch_game.py (the overlap is in it two times). "
             "It needs a fresh conversion of the game; nothing was changed.")
DONE = {}   # file: the tags of its steps so far
def patch(rel, pairs, tag, later=()):   # later: tags of the steps that take this one's tag out again
    f = B / rel; s = f.read_text(encoding="utf-8")
    DONE.setdefault(rel, []).append((tag, *later))
    if any(t in s for t in DONE[rel][-1]): print("already patched:", rel); return
    for old, new in pairs:
        assert s.count(old) == 1, (rel, s.count(old), old[:60])
        s = s.replace(old, new)
    for tags in DONE[rel]:   # a step whose tag is gone would be done again by the next run
        assert any(t in s for t in tags), f"{rel}: {tag} leaves no {tags[0]} in it, name it in that step's 'later'"
    f.write_text(s, encoding="utf-8", newline="\n")
    o = B / "out/obj" / (f.stem + ".o")
    if o.exists(): o.replace(o.with_suffix(".o.before-patch"))
    print("patched:", rel)
GET = '''// flash.ui.ContextMenu.builtInItems: a plain object per menu, flags default true. BBR-PATCH
static Avm2Value cm_builtinitems_get(Avm2Activation* act)
{
	static const char* const names[] = { "forwardAndBack", "loop", "play", "print",
	                                     "quality", "rewind", "save", "zoom" };
	Avm2Context* ctx = act->ctx;
	Avm2Object* self = act->this_val.kind == AVM2_VALUE_OBJECT
		? act->this_val.u.obj : NULL;
	if (self != NULL)
	{
		Avm2Value* v = avm2_object_find_dynamic(self, "__builtInItems", 14);
		if (v != NULL) return *v;
	}
	Avm2Value items = avm2_op_newobject(act, NULL, 0);
	if (self != NULL)
		avm2_object_set_dynamic(ctx, self, "__builtInItems", 14, items)->dont_enum = 1;
	for (int i = 0; i < 8; i++)
		avm2_object_set_dynamic(ctx, items.u.obj, names[i], (uint32_t) strlen(names[i]),
		                        avm2_bool(true));
	return items;
}

static Avm2Value cm_builtinitems_set(Avm2Activation* act)
{
	if (act->this_val.kind == AVM2_VALUE_OBJECT && act->argc > 0)
		avm2_object_set_dynamic(act->ctx, act->this_val.u.obj, "__builtInItems", 14,
		                        act->args[0])->dont_enum = 1;
	return avm2_undefined();
}

'''
A = "// flash.ui.ContextMenuItem — cosmetic."
R = '''		avm2_builtin_add_getset(ctx, cm, "customItems", cm_customitems_get,
		                        cm_customitems_set);
'''
patch("runtime/src/avm2/avm2_text.c", [(A, GET + A), (R, R + '''		avm2_builtin_add_getset(ctx, cm, "builtInItems", cm_builtinitems_get,
		                        cm_builtinitems_set);
''')], "BBR-PATCH")
L = "runtime/third_party/libtess2/"
for f in ("bucketalloc", "dict", "geom", "mesh", "priorityq", "sweep"):   # they share tess.h
    o = B / "out/obj" / (f + ".o")
    if "BBR-TESSCACHE" not in (B / L / "tess.h").read_text() and o.exists():
        o.replace(o.with_suffix(".o.before-patch"))
E = "\tjmp_buf env;\t\t\t/* place to jump to when memAllocs fail */\n"
patch(L + "tess.h", [(E, E + "\n\tunsigned char *rec;\t/* BBR-TESSCACHE: contours as given */\n\tsize_t recLen, recCap;\n")], "BBR-TESSCACHE")
inc = (pathlib.Path(__file__).parent / "tess_cache.inc").read_text(encoding="utf-8")
G = "int tessGetVertexCount( TESStesselator *tess )"
patch(L + "tess.c", [
    ("void tessAddContour( TESStesselator *tess, int size,", "static void tessAddContourNow( TESStesselator *tess, int size,"),
    ("int tessTesselate( TESStesselator *tess, int windingRule,", "static int tessTesselateNow( TESStesselator *tess, int windingRule,"),
    ("\ttess->mesh = NULL;\n\n\ttess->status = TESS_STATUS_OK;\n", "\ttess->mesh = NULL;\n\ttess->rec = NULL;\n\ttess->recLen = tess->recCap = 0;\n\n\ttess->status = TESS_STATUS_OK;\n"),
    ("\tdeleteBucketAlloc( tess->regionPool );\n", "\tfree( tess->rec );\n\tdeleteBucketAlloc( tess->regionPool );\n"),
    (G, inc.strip("\n") + "\n\n" + G)], "BBR-TESSCACHE")
for rel in patch_shop.FILES:   # no GET MORE MONEY in the shop, share buttons keep their colour
    f = B / rel; s = f.read_text(encoding="utf-8")
    t = patch_shop.apply(rel, s)
    if t == s: print("already patched:", rel); continue
    f.write_text(t, encoding="utf-8", newline="\n"); print("patched:", rel)
patch("RecompiledABC/abc_timeline.c", [   # the achievement said "cybord jawbreaker": letter 68 (d) becomes 71 (g) in the table the drawing reads
    ("\t{ 48, 68, 3749, 220, 0.013671875f, 0x591226u },", "\t{ 48, 71, 3749, 220, 0.013671875f, 0x591226u },   // BBR-CYBORG")], "BBR-CYBORG")
patch("RecompiledABC/abc378_methods_0.c", [   # MainChar.throwMe: which song this flight (winport/win_songs.c)
    ("""292, &__ic); }
\t// 4: IfFalse -> 11
\tsp--; if (!avm2_to_boolean_fast(stk[sp])) goto op_11;
\t// 5: FindPropStrict mn[128] sound::SoundManager
""", """292, &__ic); }
\t// 4: IfFalse -> 11
\textern int bbr_song_pick(void);
\tconst int bbr_song = bbr_song_pick();   // BBR-SONG: -1 the game chooses
\tsp--; if (bbr_song < 0 ? !avm2_to_boolean_fast(stk[sp]) : bbr_song != 0) goto op_11;
\t// 5: FindPropStrict mn[128] sound::SoundManager
"""),
    ("""\t// 17: IfFalse -> 24
\tsp--; if (!avm2_to_boolean_fast(stk[sp])) goto op_24;
\t// 18: FindPropStrict mn[128] sound::SoundManager
""", """\t// 17: IfFalse -> 24
\tsp--; if (bbr_song < 0 ? !avm2_to_boolean_fast(stk[sp]) : bbr_song >= 2) goto op_24;   // BBR-SONG
\t// 18: FindPropStrict mn[128] sound::SoundManager
""")], "BBR-SONG")
patch("RecompiledABC/abc378_methods_0.c", [   # song 4
    ("""\tstk[sp++] = avm2_string(&act->file->data->strings[385]);
\t// 27: CallProperty mn[293] registerBGM, args=1
""", """\tstk[sp++] = avm2_string(bbr_song == 3 ? avm2_string_from_literal(act->ctx, "music32") : &act->file->data->strings[385]);   // BBR-4SONG
\t// 27: CallProperty mn[293] registerBGM, args=1
""")], "BBR-4SONG")
# always: the flight timer shows as BBR_TIMER says: 1 always, 0 never, unset as in Flash (after the game is beaten).
# GameplayMain's "if finishedGame, timer to frame 1, else to frame 2 (empty)"; finishedGame itself is not touched.
F = "\t// 425: GetPropertyStatic mn[115] finishedGame\n\t{ static Avm2InlineCache __ic; stk[sp - 1] = avm2_op_getproperty_static_ic(act, stk[sp - 1], 115, &__ic); }\n\t// 426: IfFalse -> 436\n"
patch("RecompiledABC/abc5_methods.c", [
    (F + "\tsp--; if (!avm2_to_boolean_fast(stk[sp])) goto op_436;\n",
     F + """	extern char* getenv(const char*);
	const char* bbr_timer = getenv("BBR_TIMER");   // BBR-TIMER
	sp--; if (bbr_timer != NULL && (bbr_timer[0] == '0' || bbr_timer[0] == '1') ? bbr_timer[0] == '0' : !avm2_to_boolean_fast(stk[sp])) goto op_436;
""")], "BBR-TIMER")
# always: one time box. The Flash game leaves the blinking doors' box up in survival, where nothing fills it in, and beside the
# flight timer once the game is beaten, where both show the same time.
patch("RecompiledABC/abc5_methods.c", [
    ("? bbr_timer[0] == '0' : !avm2_to_boolean_fast(stk[sp])) goto op_436;\n",
     "? bbr_timer[0] == '0' : !avm2_to_boolean_fast(stk[sp])) { bbr_doors_off = 0; goto op_436; }\n\tbbr_doors_off = 1;   // BBR-ONEBOX\n"),
    ("\t// 447: Not\n", "\tif (avm2_to_boolean_fast(stk[sp - 1])) bbr_doors_off = 1;\n\t// 447: Not\n"),
    ("\t// 510: IfFalse -> 520\n\tsp--; if (!avm2_to_boolean_fast(stk[sp])) goto op_520;\n",
     "\t// 510: IfFalse -> 520\n\tsp--; if (bbr_doors_off || !avm2_to_boolean_fast(stk[sp])) goto op_520;\n"),
    ('#include "abc_gen.h"\n', '#include "abc_gen.h"\nint bbr_doors_off;   // 1 = the blinking doors\' time box stays hidden\n')], "BBR-ONEBOX")
patch("RecompiledABC/abc333_methods.c", [   # Door.hideTimedDoorTimer slides the box away: it would flash up first
    ("\tavm2_setup_locals(loc, 1, act, 16);\n",
     "\tavm2_setup_locals(loc, 1, act, 16);\n\textern int bbr_doors_off;   // BBR-ONEBOX\n\tif (bbr_doors_off) return avm2_undefined();\n")], "BBR-ONEBOX")
# always: survival waits 10 frames before the wipe, as story mode does, so that the hand is seen hitting the bell.
S = '\t// 23: PushString str[309] "transition"\n\tstk[sp++] = avm2_string(&act->file->data->strings[309]);\n'
G = "\t// 24: CallProperty mn[51] getItem, args=1\n\t{ static Avm2InlineCache __ic; sp -= 2; stk[sp] = avm2_op_callproperty_ic(act, stk[sp], 51, &stk[sp + 1], 1, &__ic); sp++; }\n"
M = "\t// 21: FindPropStrict mn[50] me\n\t{ static Avm2FindCache __fc; stk[sp++] = avm2_object_value(avm2_op_findpropstrict_ic(act, lscope, scope_n, 50, 1, 1, &__fc)); }\n\t// 22: GetPropertyStatic mn[50] me\n\t{ static Avm2InlineCache __ic; stk[sp - 1] = avm2_op_getproperty_static_ic(act, stk[sp - 1], 50, &__ic); }\n"
patch("RecompiledABC/abc68_methods.c", [
    (M + S + G + "\t// 25: CallProperty mn[55] show, args=0\n\t{ static Avm2InlineCache __ic; sp -= 1; stk[sp] = avm2_op_callproperty_ic(act, stk[sp], 55, &stk[sp + 1], 0, &__ic); sp++; }\n",
     "\t// BBR-BELL: new DelayedTask(me.getItem(\"transition\").show, 10), as beginGameplay\n"
     "\t{ static Avm2FindCache __fc; stk[sp++] = avm2_object_value(avm2_op_findpropstrict_ic(act, lscope, scope_n, 140, 1, 1, &__fc)); }\n"
     + M + S + G +
     "\t{ static Avm2InlineCache __ic; stk[sp - 1] = avm2_op_getproperty_static_ic(act, stk[sp - 1], 55, &__ic); }\n"
     "\tstk[sp++] = avm2_integer(10);\n"
     "\tsp -= 3; stk[sp] = avm2_op_constructprop(act, stk[sp], 140, &stk[sp + 1], 2); sp++;\n")], "BBR-BELL")
# always: what records.txt and the pause on leaving the window need to know (winport/win_records.c), and the controller's shake
def at(n, m, more):   # first thing in method m, which has n locals
    s = f"\tavm2_setup_locals(loc, {n}, act, {m});\n"
    return s, s + more
patch("RecompiledABC/abc5_methods.c", [   # GameplayMain: failed, sendKongStats, onThroughTheBag, and the throw (the clock back to 0)
    at(2, 13, "\tbbr_flight_over();\n"),
    at(1, 14, "\tbbr_flight_end(1);\n"),
    ("\t// 227: SetPropertyStatic mn[172] elapsedTime\n", "\tbbr_flight_start();\n\t// 227: SetPropertyStatic mn[172] elapsedTime\n"),
    ("\t// 5: CallProperty mn[269] showEnding, args=0\n", "\tbbr_flight_end(0);\n\t// 5: CallProperty mn[269] showEnding, args=0\n"),
    ('#include "abc_gen.h"\n', '#include "abc_gen.h"\nvoid bbr_flight_start(void), bbr_flight_over(void), bbr_flight_end(int);   // BBR-RECORDS\n')], "BBR-RECORDS")
patch("RecompiledABC/abc333_methods.c", [   # Door.checkDoorsMissions: which giant door it is
    (f'\t// {op}: PushString str[{s}] "rainbows_{w}"\n', f'\tbbr_record_door({i});\n\t// {op}: PushString str[{s}] "rainbows_{w}"\n')
    for i, (op, s, w) in enumerate([(36, 150, "ra"), (124, 160, "sd"), (202, 161, "gf"), (280, 162, "wm")])] + [
    ('#include "abc_gen.h"\n', '#include "abc_gen.h"\nvoid bbr_record_door(int);   // BBR-RECORDS\n')], "BBR-RECORDS")
patch("RecompiledABC/abc98_methods.c", [   # ExtendedCam.camShake(time, amplitudeY, amplitudeX, cadency)
    at(6, 33, "\twin_pad_shake(avm2_coerce_to_number(act->ctx, loc[1]), avm2_coerce_to_number(act->ctx, loc[2]), avm2_coerce_to_number(act->ctx, loc[3]));\n"),
    ('#include "abc_gen.h"\n', '#include "abc_gen.h"\nvoid win_pad_shake(double, double, double);   // BBR-RUMBLE\n')], "BBR-RUMBLE")
import patch_wide_game; patch_wide_game.apply_game(patch)   # BBR_WIDE: the arena's stands
# always: a gate's pieces come out of the gate itself. MiniDoor.open3 puts them where Bison is, which at speed is well past it
# (the way out is touched from 2447 units on, the drawing ends at 2588; its right crack is at 2537).
patch("RecompiledABC/abc380_methods.c", [
    ("\t// 662: SetPropertyStatic mn[40] x\n",
     """\t{   // BBR-PIECES
\t\tbool found = false;
\t\tconst double end = avm2_coerce_to_number(act->ctx, avm2_get_public_property(act->ctx, loc[0], "x", 1, &found)) + 2537.0;
\t\tif (found && avm2_coerce_to_number(act->ctx, stk[sp - 1]) > end) stk[sp - 1] = avm2_number(end);
\t}
\t// 662: SetPropertyStatic mn[40] x
"""),
    ('#include "abc_gen.h"\n', '#include "abc_gen.h"\nextern Avm2Value avm2_get_public_property(Avm2Context*, Avm2Value, const char*, size_t, bool*);\n')], "BBR-PIECES")
# Pressing Skip (or Play, or Retry) again while a level was already starting started it twice: two levels over each
# other. One start at a time: from the press until 2.5 s after the level is in, every other press does nothing.
# If the level never came (15 s), pressing works again.
F68 = "RecompiledABC/abc68_methods.c"   # intrface.FPI
ONCE = """// BBR-ONCE (tools/patch_game.py): one start of a level at a time
extern unsigned long long SDL_GetTicks(void);
static unsigned long long bbr_start_at, bbr_start_in;
static int bbr_start_on;
static int bbr_start_busy(void)
{
\tconst unsigned long long now = SDL_GetTicks();
\treturn bbr_start_on ? now - bbr_start_at < 15000 : bbr_start_in != 0 && now - bbr_start_in < 2500;
}
static void bbr_start_go(void) { bbr_start_on = 1; bbr_start_at = SDL_GetTicks(); }
static void bbr_start_done(void) { bbr_start_on = 0; bbr_start_in = SDL_GetTicks(); }
"""
def once(n):   # a press that starts a level: beginUnlimitedGameplay (73), beginGameplay (77), resetLevel (89)
    s = f"\tavm2_setup_locals(loc, 2, act, {n});\n"
    return s, s + "\tif (bbr_start_busy()) return avm2_undefined();\n"
def done(n):   # the level is in: beginGameplay2 (75), beginGameplay4 (76), resetLevel2 (90)
    s = f"\treturn avm2_op_coerce_return(act, {n}, avm2_undefined());\n"
    return s, "\tbbr_start_done();\n" + s
GO = "\treturn avm2_op_coerce_return(act, %d, avm2_undefined());\n}"
patch(F68, [('#include <avm2/avm2_globals.h>\n', '#include <avm2/avm2_globals.h>\n' + ONCE),
    once(73), once(77), once(89), done(75), done(76), done(90),
    (GO % 73, "\tbbr_start_go();\n" + GO % 73), (GO % 77, "\tbbr_start_go();\n" + GO % 77),   # 77 goes to 73 for survival, and returns before
    ('\t// 37: PushString str[307] "transitionSwitch"\n', '\tbbr_start_go();\n\t// 37: PushString str[307] "transitionSwitch"\n')], "BBR-ONCE")
patch_bake.apply_game(patch)   # sharp_art (BBR_ART): sharper moving pictures
if silent:
    H ="\tavm2_setup_locals(loc, 6, act, 28);\n"
    patch("RecompiledABC/abc12_methods.c", [(H, H + "\treturn avm2_null(); // BBR-SILENT\n")], "BBR-SILENT")
else:   # sound is built in: take the mute out again
    f = B / "RecompiledABC/abc12_methods.c"; s = f.read_text(encoding="utf-8"); mute = "\treturn avm2_null(); // BBR-SILENT\n"
    if mute in s: f.write_text(s.replace(mute, ""), encoding="utf-8", newline="\n"); print("unmuted:", f.name)
