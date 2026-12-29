# Runtime steps that make the game's own logic faster (used by patch_win.py). Each list holds (old, new, count).

# avm2_display.c: a character is found through a table by id, not by walking 1940 entries (twice per object per frame).
def _table(T, fn, args, count, arr, mcount, marr, field="char_id", owner=False):
    head = f"static const {T}* {fn}({args})\n{{\n"
    own_t = "\tstatic const Avm2MovieTables* own[65536];\n" if owner else ""
    own_m = "own[c->FIELD] = t; ".replace("FIELD", field) if owner else ""
    own_0 = "own[c->FIELD] = NULL; ".replace("FIELD", field) if owner else ""
    own_r = "\tif (owner != NULL) *owner = own[char_id];\n" if owner else ""
    return (head, head + f"""\tstatic const {T}* tab[65536];
{own_t}\tstatic uint32_t built = ~0u;
\tif (built != g_child_movie_count)   // first entry with an id wins, the main movie before the others
\t{{
\t\tbuilt = g_child_movie_count;
\t\tfor (uint32_t m = g_child_movie_count; m-- > 0; )
\t\t{{
\t\t\tconst Avm2MovieTables* t = g_child_movies[m];
\t\t\tfor (uint32_t i = t->{mcount}; i-- > 0; ) {{ const {T}* c = &t->{marr}[i]; tab[c->{field}] = c; {own_m}}}
\t\t}}
\t\tfor (uint32_t i = {count}; i-- > 0; ) {{ const {T}* c = &{arr}[i]; tab[c->{field}] = c; {own_0}}}
\t}}
{own_r}\treturn tab[char_id];
""", 1)

DISPLAY = [
    _table("Avm2TimelineData", "timeline_for_char", "uint16_t char_id", "avm2_generated_timeline_count", "avm2_generated_timelines", "timeline_count", "timelines"),
    _table("Avm2CharInfo", "char_info", "uint16_t char_id", "avm2_generated_char_count", "avm2_generated_chars", "char_count", "chars"),
    _table("Avm2StaticTextData", "statictext_for", "uint16_t char_id", "avm2_generated_statictext_count", "avm2_generated_statictexts", "statictext_count", "statictexts"),
    _table("Avm2ShapeGeom", "shape_geom_for_in", "uint16_t char_id,\n                                              const Avm2MovieTables** owner", "avm2_generated_shape_geom_count", "avm2_generated_shape_geom", "shape_geom_count", "shape_geom", owner=True),
]

# avm2_display.c: a letter is cut into triangles once per place, size and font, not every frame. The key is exact, so
# the triangles are the ones the first cut gave.
DISPLAY += [
    ("static void avm2_render_glyphs(Avm2Context* ctx, const Avm2GlyphPlacement* gl,\n                              uint32_t n, uint32_t xid, uint32_t cxid)\n{\n",
     """typedef struct { const Avm2FontData* fd; uint32_t g; double s, x, y; int nt; float* v; } CutGlyph;
static CutGlyph g_cut[4096];

static CutGlyph* cut_glyph(const Avm2FontData* fd, uint32_t g, double s, double x, double y)
{
	uint64_t k[4] = { (uintptr_t) fd ^ ((uint64_t) g << 48) };
	memcpy(&k[1], &s, 8); memcpy(&k[2], &x, 8); memcpy(&k[3], &y, 8);
	uint64_t h = 0;
	for (int i = 0; i < 4; i++) { h = (h ^ k[i]) * 0x9E3779B97F4A7C15ull; h ^= h >> 29; }
	CutGlyph* c = &g_cut[h & 4095];
	if (c->fd == fd && c->g == g && c->s == s && c->x == x && c->y == y) return c;
	free(c->v);
	c->fd = fd; c->g = g; c->s = s; c->x = x; c->y = y; c->nt = -1; c->v = NULL;
	return c;
}

static void avm2_render_glyphs(Avm2Context* ctx, const Avm2GlyphPlacement* gl,
                              uint32_t n, uint32_t xid, uint32_t cxid)
{
""", 1),
    ("\t\tfloat* pts = (float*) malloc((size_t) np * 2 * sizeof(float));\n\t\tif (pts == NULL) continue;\n\t\tfor (uint32_t i = 0; i < np; i++)\n\t\t{\n\t\t\tpts[i * 2]     = (float) (bx + s",
     """\t\tCutGlyph* cut = cut_glyph(fd, g, s, bx, by);
		if (cut->nt >= 0)
		{
			if (cut->nt == 0) continue;
			if (bopen && gl[gi].color != bcolor)
			{
				avm2_flush_glyph_batch(batch, bn, bcolor, xid, cxid);
				bn = 0;
			}
			bcolor = gl[gi].color;
			bopen = 1;
			const uint32_t need = bn + (uint32_t) cut->nt * 6;
			if (need > bcap)
			{
				uint32_t ncap = bcap ? bcap : 4096;
				while (ncap < need) ncap *= 2;
				float* nb = (float*) realloc(batch, (size_t) ncap * sizeof(float));
				if (nb == NULL) continue;
				batch = nb; bcap = ncap;
			}
#ifdef LOWQ_RAW_PATH
			avm2_glyph_raw_add(&gl[gi]);
#endif
			memcpy(batch + bn, cut->v, (size_t) cut->nt * 6 * sizeof(float));
			bn = need;
			continue;
		}
		float* pts = (float*) malloc((size_t) np * 2 * sizeof(float));
		if (pts == NULL) continue;
		for (uint32_t i = 0; i < np; i++)
		{
			pts[i * 2]     = (float) (bx + s""", 1),
    ("\t\t\t\tint nt = tessGetElementCount(tess);\n\t\t\t\tif (nt > 0)\n\t\t\t\t{\n\t\t\t\t\tif (bopen && gl[gi].color != bcolor)",
     """\t\t\t\tint nt = tessGetElementCount(tess);
				cut->v = nt > 0 ? (float*) malloc((size_t) nt * 6 * sizeof(float)) : NULL;
				cut->nt = nt <= 0 ? 0 : cut->v != NULL ? nt : -1;
				for (int i = 0; cut->v != NULL && i < nt * 3; i++)
				{
					cut->v[i * 2] = v[el[i] * 2];
					cut->v[i * 2 + 1] = v[el[i] * 2 + 1];
				}
				if (nt > 0)
				{
					if (bopen && gl[gi].color != bcolor)""", 1),
]

# avm2_events.c: a listener added with useWeakReference does not keep its object alive, and neither does the
# list of objects that hear enterFrame. Without this every task the game ever made stayed in both.
EVENTS = [
    ("#include <string.h>\n", "#include <string.h>\n#include <stdlib.h>\n", 1),
    ("\tint32_t priority;\n\tuint8_t use_capture;\n};", "\tint32_t priority;\n\tuint8_t use_capture;\n\tuint8_t weak;\n};", 1),
    ("                        const Avm2String* type, Avm2Value fn, int use_capture,\n                        int32_t priority)\n{",
     "                        const Avm2String* type, Avm2Value fn, int use_capture,\n                        int32_t priority, int weak)\n{", 1),
    ("\tnl->use_capture = (uint8_t) use_capture;\n",
     "\tnl->use_capture = (uint8_t) use_capture;\n\t// Only a method of an object can be let go: that object is what the script forgets.\n"
     "\tnl->weak = weak && fn.kind == AVM2_VALUE_OBJECT && fn.u.obj != NULL && fn.u.obj->fn_has_receiver\n"
     "\t           && fn.u.obj->fn_receiver.kind == AVM2_VALUE_OBJECT && fn.u.obj->fn_receiver.u.obj != NULL;\n", 1),
    ("\ted_list_add(ctx, ext, type, listener, use_capture, priority);\n\tbroadcast_register(ctx, act->this_val.u.obj, type);",
     "\tint weak = act->argc > 4 && avm2_coerce_to_boolean(act->args[4]);\n"
     "\ted_list_add(ctx, ext, type, listener, use_capture, priority, weak);\n\tbroadcast_register(ctx, act->this_val.u.obj, type);", 1),
    ("\t(void) ctx;\n\tfor (int i = 0; i < 4; i++)\n\t{\n\t\tBroadcastBucket* b = &g_broadcast[i];\n\t\tfor (uint32_t j = 0; j < b->count; j++) avm2_gc_mark_object(b->objs[j]);\n\t}\n}",
     """\t(void) ctx;   // the lists themselves hold nothing: avm2_events_gc_weak drops what died
}

static Avm2Object** g_weak_eds = NULL;   // dispatchers with a weak listener, reached by this mark
static uint32_t g_weak_ed_count = 0, g_weak_ed_cap = 0;

static int weak_ed_note(Avm2Object* o)
{
	if (g_weak_ed_count == g_weak_ed_cap)
	{
		uint32_t nc = g_weak_ed_cap == 0 ? 256 : g_weak_ed_cap * 2;
		Avm2Object** grown = realloc(g_weak_eds, nc * sizeof(Avm2Object*));
		if (grown == NULL) return 0;
		g_weak_eds = grown;
		g_weak_ed_cap = nc;
	}
	g_weak_eds[g_weak_ed_count++] = o;
	return 1;
}

void avm2_events_gc_weak_begin(void) { g_weak_ed_count = 0; }

// Marks the weak listeners whose object is alive. 1 = marked something, so the caller drains and asks again.
int avm2_events_gc_weak_mark(Avm2Context* ctx)
{
	int any = 0;
	for (uint32_t i = 0; i < g_weak_ed_count; i++)
	{
		if (!avm2_gc_is_marked(g_weak_eds[i])) continue;
		for (EDListener* l = avm2_dispatcher_ext_of(ctx, g_weak_eds[i])->head; l != NULL; l = l->next)
			if (l->weak && !avm2_gc_is_marked(l->fn.u.obj) && avm2_gc_is_marked(l->fn.u.obj->fn_receiver.u.obj))
			{
				avm2_gc_mark_value(l->fn);
				any = 1;
			}
	}
	return any;
}

// After a complete mark, before the sweep: forgets the listeners and enterFrame hearers that died.
void avm2_events_gc_weak_sweep(Avm2Context* ctx)
{
	for (uint32_t i = 0; i < g_weak_ed_count; i++)
	{
		if (!avm2_gc_is_marked(g_weak_eds[i])) continue;
		for (EDListener** link = &avm2_dispatcher_ext_of(ctx, g_weak_eds[i])->head; *link != NULL; )
		{
			EDListener* l = *link;
			if (l->weak && !avm2_gc_is_marked(l->fn.u.obj)) { *link = l->next; ed_ref_add(l->fn, (uint32_t) -1); heap_free(ctx->app, l); }
			else link = &l->next;
		}
	}
	g_weak_ed_count = 0;
	for (int i = 0; i < 4; i++)
	{
		BroadcastBucket* b = &g_broadcast[i];
		uint32_t k = 0;
		for (uint32_t j = 0; j < b->count; j++) if (avm2_gc_is_marked(b->objs[j])) b->objs[k++] = b->objs[j];
		b->count = k;
	}
}""", 1),
    ("\tfor (EDListener* l = ext->head; l != NULL; l = l->next)\n\t{\n\t\tavm2_gc_mark_value(l->fn);\n",
     "\tint noted = 0;\n\tfor (EDListener* l = ext->head; l != NULL; l = l->next)\n\t{\n"
     "\t\tif (l->weak && !noted) noted = weak_ed_note(o) ? 1 : -1;\n"
     "\t\tif (!l->weak || noted < 0) avm2_gc_mark_value(l->fn);\n", 1),
]

# avm2_events.c: every new listener was searched for in the whole list before it was added (thousands of entries on
# the game's two busiest dispatchers, hundreds of new listeners in the launch frame). A count per listener object says
# when no list anywhere has it, and then there is nothing to search for. An object is equal only to itself
# (avm2_strict_eq), nodes are made only in ed_list_add and unlinked only in the three places counted here.
EVENTS += [
    ("static int ed_list_contains(EDListener* head, const Avm2String* type,\n                            Avm2Value fn, int use_capture)\n{\n",
     """// How many listener nodes hold each listener object. Objects share slots, so a count can be too high, never too low.
static uint32_t g_ed_refs[1 << 18];
static uint32_t* ed_ref(const Avm2Object* o)
{
	return &g_ed_refs[((uint64_t) (uintptr_t) o * 0x9E3779B97F4A7C15ull) >> 46];
}
static void ed_ref_add(Avm2Value fn, uint32_t d) { if (fn.kind == AVM2_VALUE_OBJECT) *ed_ref(fn.u.obj) += d; }
static int ed_nowhere(Avm2Value fn) { return fn.kind == AVM2_VALUE_OBJECT && *ed_ref(fn.u.obj) == 0; }

static int ed_list_contains(EDListener* head, const Avm2String* type,
                            Avm2Value fn, int use_capture)
{
	if (ed_nowhere(fn)) return 0;
""", 1),
    ("static void ed_list_remove(Avm2EventDispatcherExt* ext, const Avm2String* type,\n                           Avm2Value fn, int use_capture)\n{\n",
     "static void ed_list_remove(Avm2EventDispatcherExt* ext, const Avm2String* type,\n                           Avm2Value fn, int use_capture)\n{\n\tif (ed_nowhere(fn)) return;\n", 1),
    ("\t\t{\n\t\t\t*link = l->next;\n\t\t}\n", "\t\t{\n\t\t\t*link = l->next;\n\t\t\ted_ref_add(l->fn, (uint32_t) -1);\n\t\t}\n", 1),
    ("\t\tif (avm2_string_equals(cur->type, type) && cur->priority < priority)\n",
     "\t\tif (cur->priority < priority && avm2_string_equals(cur->type, type))\n", 1),
    ("\tnl->next = *link;\n\t*link = nl;\n", "\ted_ref_add(fn, 1);\n\tnl->next = *link;\n\t*link = nl;\n", 1),
    ("\t\tEDListener* next = l->next;\n\t\theap_free(ctx->app, l);\n",
     "\t\tEDListener* next = l->next;\n\t\ted_ref_add(l->fn, (uint32_t) -1);\n\t\theap_free(ctx->app, l);\n", 1),
]

# avm2_gc.c: the two calls above, and the list of all strings put in order digit by digit instead of by qsort
# (140 000 strings: 37 ms of a 68 ms pause).
GC = [
    ("static void gc_collect(Avm2Context* ctx)\n{\n",
     """extern void avm2_events_gc_weak_begin(void);
extern int avm2_events_gc_weak_mark(Avm2Context* ctx);
extern void avm2_events_gc_weak_sweep(Avm2Context* ctx);

static void str_sort(Avm2String** a, uint32_t n)
{
	static Avm2String** tmp = NULL;
	static uint32_t cap = 0;
	uintptr_t lo = UINTPTR_MAX, hi = 0;
	int ordered = 1;
	for (uint32_t i = 0; i < n; i++)
	{
		uintptr_t p = (uintptr_t) a[i];
		if (p < lo) lo = p;
		if (p < hi) ordered = 0; else hi = p;
	}
	if (ordered) return;
	if (cap < n)
	{
		Avm2String** grown = realloc(tmp, (size_t) n * 2 * sizeof(Avm2String*));
		if (grown == NULL) { qsort(a, n, sizeof(Avm2String*), str_census_ptr_cmp); return; }
		tmp = grown; cap = n * 2;
	}
	Avm2String** from = a; Avm2String** to = tmp;
	for (int shift = 3; shift < 64 && ((hi - lo) >> shift) != 0; shift += 11)
	{
		uint32_t at[2049] = { 0 };
		for (uint32_t i = 0; i < n; i++) at[((((uintptr_t) from[i] - lo) >> shift) & 2047) + 1]++;
		for (int i = 0; i < 2048; i++) at[i + 1] += at[i];
		for (uint32_t i = 0; i < n; i++) to[at[(((uintptr_t) from[i] - lo) >> shift) & 2047]++] = from[i];
		Avm2String** t = from; from = to; to = t;
	}
	if (from != a) memcpy(a, from, n * sizeof(Avm2String*));
}

static void gc_collect(Avm2Context* ctx)
{
	avm2_events_gc_weak_begin();
""", 1),
    ("\tqsort(g_str_census_sorted, g_str_census_count, sizeof(Avm2String*), str_census_ptr_cmp);", "\tstr_sort(g_str_census_sorted, g_str_census_count);", 1),
    ("\t\tweak_dict_hold();\n\n", "\t\tweak_dict_hold();\n\twhile (!g_gc_mark_failed && avm2_events_gc_weak_mark(ctx)) gc_drain();\n\n", 1),
    ("\tweak_dict_sweep();\n\n", "\tweak_dict_sweep();\n\tavm2_events_gc_weak_sweep(ctx);\n\n", 1),
]
