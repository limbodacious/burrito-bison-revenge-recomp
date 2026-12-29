// BBR_STEP=<n> (tests): what is on screen and what the player owns, printed every n frames (win_platform.c
// then waits for the test's clicks). Added to avm2_display.c by tools/patch_win.py, after intro.inc.
static Avm2Value bbr_prop(Avm2Context* ctx, Avm2Value of, const char* name)
{
	if (of.kind != AVM2_VALUE_OBJECT || of.u.obj == NULL) return avm2_undefined();
	return avm2_get_public_property(ctx, of, name, (uint32_t) strlen(name), NULL);
}

static int bbr_named(const Avm2Class* c, const char* name)
{
	return c->name.name_len == strlen(name) && memcmp(c->name.name, name, c->name.name_len) == 0;
}

// Buttons, screens, popups and tutorial boxes; NULL = nothing a test looks for.
static const char* bbr_kind(const Avm2Class* cls)
{
	for (const Avm2Class* c = cls; c != NULL; c = c->super_class)
		if (bbr_named(c, "GenericButton") || bbr_named(c, "SimpleButton") || bbr_named(c, "InterfaceItem")) return "b";
	const char* n = cls->name.name; const uint32_t len = cls->name.name_len;
	static const char* const starts[] = { "s_", "bt_", "tuto", "popup", "help", "comic", "transition", "ending", "mission" };
	for (size_t i = 0; i < sizeof(starts) / sizeof(starts[0]); i++)
		if (len >= strlen(starts[i]) && memcmp(n, starts[i], strlen(starts[i])) == 0) return "s";
	if ((len >= 6 && memcmp(n + len - 6, "Screen", 6) == 0) || (len >= 5 && memcmp(n + len - 5, "Popup", 5) == 0)) return "s";
	return NULL;
}

static void bbr_walk(Avm2Context* ctx, Avm2Object* o, int depth, int* left)
{
	Avm2DisplayObjectExt* x = avm2_display_ext_of(ctx, o);
	if (x == NULL || !x->visible || x->alpha_fixed8 <= 0 || depth > 12 || *left <= 0) return;
	const char* kind = o->cls != NULL ? bbr_kind(o->cls) : NULL;
	if (kind != NULL)
	{
		const Avm2Value stage = avm2_object_value(ctx->stage);
		const Avm2Value r = avm2_call_public_property(ctx, avm2_object_value(o), "getBounds", 9, &stage, 1);
		const double l = avm2_coerce_to_number(ctx, bbr_prop(ctx, r, "x")), t = avm2_coerce_to_number(ctx, bbr_prop(ctx, r, "y"));
		const double w = avm2_coerce_to_number(ctx, bbr_prop(ctx, r, "width")), h = avm2_coerce_to_number(ctx, bbr_prop(ctx, r, "height"));
		if (w > 0 && h > 0 && l + w > 0 && t + h > 0 && l < 720 && t < 480)   // on the screen
		{
			fprintf(stderr, " %s:%.*s@%.0f,%.0f,%d", kind, (int) o->cls->name.name_len, o->cls->name.name, l + w / 2, t + h / 2,
			        x->alpha_fixed8 > 150);
			for (const Avm2Class* c = o->cls; c != NULL; c = c->super_class)
				if (bbr_named(c, "ShopButton"))   // a thing for sale: its price (-1: locked or maxed) and level name
				{
					const Avm2Value me = avm2_object_value(o), tag = bbr_prop(ctx, me, "myTag");
					const int off = avm2_coerce_to_number(ctx, bbr_prop(ctx, me, "isLocked")) != 0
					             || avm2_coerce_to_number(ctx, bbr_prop(ctx, me, "isFinished")) != 0;
					const char* text = NULL; uint32_t len = 0;
					if (tag.kind == AVM2_VALUE_STRING) { text = tag.u.str->utf8; len = tag.u.str->len; }
					fprintf(stderr, ":%.0f:%.*s", off ? -1.0 : avm2_coerce_to_number(ctx, bbr_prop(ctx, me, "cost")), (int) len, text ? text : "?");
					break;
				}
			--*left;
		}
	}
	for (uint32_t i = 0; i < x->render_len; i++) bbr_walk(ctx, x->render_list[i], depth + 1, left);
}

void bbr_state_print(int frame)
{
	Avm2Context* ctx = g_bbr_ctx;
	if (ctx == NULL || ctx->stage == NULL) { fprintf(stderr, "[ui] %d |\n", frame); return; }
	fprintf(stderr, "[ui] %d", frame);
	Avm2PropKey k = {0};
	k.name = "GameStats"; k.name_len = 9; k.ns_kind = 0x16; k.ns_uri = "";
	Avm2Object* globals = avm2_domain_find(ctx, avm2_domain_root_scope(ctx), &k);
	const Avm2Value stats = globals == NULL ? avm2_undefined() : bbr_prop(ctx, avm2_object_value(globals), "GameStats");
	const Avm2Value mine = bbr_prop(ctx, stats, "storyParams");
	if (mine.kind == AVM2_VALUE_OBJECT && mine.u.obj != NULL)
	{
		fprintf(stderr, " gold=%.0f", avm2_coerce_to_number(ctx, bbr_prop(ctx, stats, "gold")));
		static const char* const levels[] = { "launch", "bounce", "friction", "maxSpeed", "speedAdd", "cash", "cdMax", "damage",
			"damagePolice", "pantsOnFire", "stomp", "stompPet", "launchPet", "meterPet", "spawn1", "spawn2", "spawn3", "spawn4",
			"spawn5", "spawn6", "spawn7", "spawn8", "spawn9", "spawnBerzerk", "spawnZoneUnique", "opponent1", "opponent2",
			"opponent3", "opponent4" };
		for (size_t i = 0; i < sizeof(levels) / sizeof(levels[0]); i++)
		{
			char name[40];
			snprintf(name, sizeof(name), "%sLvl", levels[i]);
			const double v = avm2_coerce_to_number(ctx, bbr_prop(ctx, mine, name));
			if (v > 0) fprintf(stderr, " %s=%.0f", name, v);
		}
	}
	fprintf(stderr, " |");
	int left = 200;
	bbr_walk(ctx, ctx->stage, 0, &left);
	fprintf(stderr, "\n");
}
