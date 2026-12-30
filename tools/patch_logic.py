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

# avm2_gc.c, second part: the cleaner's pause cut up. Measured (42 collections, 126 000 objects, 126 000 strings): 45 ms in
# one frame, then 7-15 ms in each of the next frames. Marking still happens in one go between two frames, so what is dead
# is decided exactly as before; only the freeing waits. Freed per frame: 6000 objects or 24 000 strings, counted, never
# timed, so a replay does the same thing each time. Strings made while the freeing runs go on a list of their own (as new
# objects already did): the walk can't meet them. No new cleaning starts before the last one has freed everything.
# Memory: the old speed as soon as the next cleaning is due or the heap is half full, everything at once above 7/8.
# BBR_GC_SPREAD: 0 = as before, 1 = freeing spread out, 2 (default) = also a map of string starts, kept up to date as
# strings come and go, in place of collecting and sorting all of them at each cleaning (11 ms). It answers the same
# question the same way: the last string that starts at or before this address.
GC += [
    ("\tif (getenv(\"AVM2_GC_VERBOSE\") != NULL) g_gc_verbose = 1;\n",
     "\tif (getenv(\"AVM2_GC_VERBOSE\") != NULL) g_gc_verbose = 1;\n\tconst char* spread = getenv(\"BBR_GC_SPREAD\");\n\tif (spread != NULL && spread[0] != '\\0') g_gc_spread = atoi(spread);\n", 1),
    ("static void gc_configure(void)\n{\n", "static int g_gc_spread = 2;               // BBR_GC_SPREAD\n\nstatic void gc_configure(void)\n{\n", 1),
    ("void avm2_gc_enroll_string(Avm2String* s)\n{\n\ts->gc_next = g_gc_str_head;\n\ts->gc_flags = AVM2_STR_GC_HEAP;\n\tg_gc_str_head = s;\n",
     """// The map of string starts: one bit per arena cell, and above it one bit per 64 bits that are not all zero, five times,
// so the nearest start to the left is found in a few steps. Exact at all times once built (first cleaning).
#define SM_LEVELS 5
static uint64_t* g_sm[SM_LEVELS];
static int g_sm_tried = 0;

static size_t sm_cell(const void* p) { return (size_t) ((const char*) p - g_bm_base) / g_bm_cell; }
static void sm_set(size_t i)
{
	for (int l = 0; l < SM_LEVELS; l++, i >>= 6)
	{
		uint64_t was = g_sm[l][i >> 6];
		g_sm[l][i >> 6] = was | (1ull << (i & 63));
		if (was != 0) return;
	}
}
static void sm_clear(size_t i)
{
	for (int l = 0; l < SM_LEVELS; l++, i >>= 6)
		if ((g_sm[l][i >> 6] &= ~(1ull << (i & 63))) != 0) return;
}
// The last start at or before cell i; NULL = none.
static Avm2String* sm_prev(size_t i)
{
	int l = 0;
	uint64_t w = g_sm[0][i >> 6] & (~0ull >> (63 - (i & 63)));
	while (w == 0)
	{
		i >>= 6;
		if (++l == SM_LEVELS) return NULL;
		w = g_sm[l][i >> 6] & ((1ull << (i & 63)) - 1);
	}
	for (;;)
	{
		i = (i & ~(size_t) 63) | (size_t) (63 - __builtin_clzll(w));
		if (l == 0) return (Avm2String*) (g_bm_base + i * g_bm_cell);
		l--;
		w = g_sm[l][i];
		i <<= 6;
	}
}
static int sm_ready(void)
{
	if (g_sm[0] != NULL) return 1;
	if (g_sm_tried || g_gc_spread < 2 || !g_gc_strings_enabled || g_bm == NULL) return 0;
	g_sm_tried = 1;
	size_t n = g_bm_span / g_bm_cell + 1;
	if (n > (size_t) 1 << (6 * SM_LEVELS)) return 0;   // the top level must be one word
	uint64_t* made[SM_LEVELS];
	for (int l = 0; l < SM_LEVELS; l++)
	{
		n = (n + 63) / 64;
		made[l] = (uint64_t*) calloc(n, sizeof(uint64_t));
		if (made[l] == NULL) { while (l-- > 0) free(made[l]); return 0; }
	}
	memcpy(g_sm, made, sizeof made);
	for (Avm2String* s = g_gc_str_head; s != NULL; s = s->gc_next)
	{
		s->gc_flags &= ~AVM2_STR_GC_MARK;
		sm_set(sm_cell(s));
	}
	return 1;
}

// Freeing strings a part at a time. New ones wait on their own list until the walk is done.
static int g_str_sweeping;
static Avm2String* g_str_cur;
static Avm2String** g_str_link;
static Avm2String* g_str_new_head;
static Avm2String* g_str_new_tail;

void avm2_gc_enroll_string(Avm2String* s)
{
	s->gc_flags = AVM2_STR_GC_HEAP;
	if (g_sm[0] != NULL) sm_set(sm_cell(s));
	if (g_str_sweeping)
	{
		s->gc_next = g_str_new_head;
		if (g_str_new_head == NULL) g_str_new_tail = s;
		g_str_new_head = s;
	}
	else
	{
		s->gc_next = g_gc_str_head;
		g_gc_str_head = s;
	}
""", 1),
    ("\t// Greatest census string whose start <= p.\n\tuint32_t lo = 0, hi = g_str_census_count;\n",
     """	if (g_sm[0] != NULL)
	{
		Avm2String* m = sm_prev(sm_cell(p));
		if (m != NULL && (const char*) p < str_alloc_end(m))
		{
			m->gc_flags |= AVM2_STR_GC_MARK;
			if (m->gc_flags & AVM2_STR_GC_DEP)
				avm2_strbuf_owner(m)->gc_flags |= AVM2_STR_GC_MARK;
		}
		return;
	}
	// Greatest census string whose start <= p.
	uint32_t lo = 0, hi = g_str_census_count;
""", 1),
    ("extern void avm2_events_gc_weak_begin(void);\nextern int avm2_events_gc_weak_mark(",
     """// The trigger for the next cleaning, from what is still in use (was at the end of gc_collect).
static void gc_retarget(Avm2Context* ctx)
{
	if (!g_gc_adaptive) return;
	uint64_t live = heap_allocated_bytes(ctx->app);
	if (live == 0) return;
	uint64_t w = live;
	uint64_t cap = heap_capacity_bytes(ctx->app);
	if (cap > live && w > (cap - live) / 4) w = (cap - live) / 4;
	if (w > 256u * 1024 * 1024) w = 256u * 1024 * 1024;
	if (w < g_gc_watermark_base) w = g_gc_watermark_base;
	if (g_weak_dict_live && live < WEAK_DICT_SMALL_HEAP
	    && w > WEAK_DICT_WATERMARK) w = WEAK_DICT_WATERMARK;
	g_gc_watermark = w;
}

#define GC_SPREAD 6000   // objects per frame; a string is a quarter of the work
static uint32_t g_spread_frames;
static double g_spread_worst;

static void str_sweep_slice(Avm2Context* ctx, uint64_t budget)
{
	for (uint64_t n = 0; g_str_cur != NULL && (budget == 0 || n < budget); n++)
	{
		Avm2String* s = g_str_cur;
		g_str_cur = s->gc_next;
		if (s->gc_flags & AVM2_STR_GC_MARK)
		{
			s->gc_flags &= ~AVM2_STR_GC_MARK;   // white again for the next cleaning
			g_str_link = &s->gc_next;
			continue;
		}
		*g_str_link = g_str_cur;
		if (g_sm[0] != NULL) sm_clear(sm_cell(s));
		heap_free(ctx->app, s);
		g_gc_live_strings--;
		g_gc_str_swept_total++;
	}
	if (g_str_cur != NULL) return;
	if (g_str_new_head != NULL)
	{
		g_str_new_tail->gc_next = g_gc_str_head;
		g_gc_str_head = g_str_new_head;
		g_str_new_head = g_str_new_tail = NULL;
	}
	g_str_sweeping = 0;
	g_str_link = NULL;
}

// One frame's part of the freeing, or all that is left.
static void gc_sweep_step(Avm2Context* ctx, int all)
{
	if (!g_sweeping && !g_str_sweeping) return;
	const int spread = g_str_sweeping;
	uint64_t n = all ? 0 : g_gc_sweep_budget;
	double t0 = g_gc_time ? gc_now_ms() : 0;
	if (spread && n != 0)
	{
		uint64_t cap = heap_capacity_bytes(ctx->app), used = heap_allocated_bytes(ctx->app);
		int due = g_gc_bytes_since_collect >= g_gc_watermark
		    || (g_gc_enroll_cap != 0 && g_gc_enrolled_since_collect >= g_gc_enroll_cap);
		if (cap > 0 && used > cap - cap / 8) n = 0;
		else if (n > GC_SPREAD && !due && !(cap > 0 && used > cap / 2)) n = GC_SPREAD;
	}
	const int objects = g_sweeping;
	if (objects) gc_sweep_slice(ctx, n);
	if (!spread) return;
	if (!objects || n == 0) str_sweep_slice(ctx, n * 4);
	g_spread_frames++;
	if (g_gc_time)
	{
		double ms = gc_now_ms() - t0;
		if (ms > g_spread_worst) g_spread_worst = ms;
	}
	if (g_str_sweeping) return;
	gc_retarget(ctx);
	if (g_gc_time)
		fprintf(stderr, "[avm2-gc-spread] #%u freed over %u steps, slowest %.2f ms; left: %u objects, %u strings\\n",
		        g_gc_collections, g_spread_frames, g_spread_worst, g_gc_live_objects, g_gc_live_strings);
}

extern void avm2_events_gc_weak_begin(void);
extern int avm2_events_gc_weak_mark(""", 1),
    ("\tg_str_census_count = 0;\n\tfor (Avm2String* s = g_gc_str_head; s != NULL; s = s->gc_next)\n",
     "\tg_str_census_count = 0;\n\tconst int mapped = sm_ready();\n\tif (!mapped)\n\tfor (Avm2String* s = g_gc_str_head; s != NULL; s = s->gc_next)\n", 1),
    ("\tif (g_gc_time) t_strsnap = gc_now_ms();\n",
     """	if (mapped)
	{
		g_str_census_count = g_gc_live_strings;
		g_str_census_lo = g_bm_base;
		g_str_census_hi = g_bm_base + g_bm_span;
	}
	if (g_gc_time) t_strsnap = gc_now_ms();
""", 1),
    ("\tuint32_t swept = gc_sweep_slice(ctx, budget);\n",
     """	uint32_t swept = 0;
	if (g_gc_spread > 0)
	{
		// The freeing starts next frame, unless there is little of it or little memory left.
		g_str_sweeping = 1;
		g_str_cur = g_gc_strings_enabled ? g_gc_str_head : NULL;
		g_str_link = &g_gc_str_head;
		g_spread_frames = 0;
		g_spread_worst = 0;
		if (budget == 0 || (uint64_t) g_gc_live_objects + g_gc_live_strings / 4 <= GC_SPREAD)
		{
			swept = g_gc_live_objects;
			gc_sweep_step(ctx, 1);
			swept -= g_gc_live_objects;
		}
	}
	else swept = gc_sweep_slice(ctx, budget);
""", 1),
    ("\tuint32_t str_swept = 0;\n\tif (g_gc_strings_enabled)\n", "\tuint32_t str_swept = 0;\n\tif (g_gc_strings_enabled && g_gc_spread <= 0)\n", 1),
    ("""	if (g_gc_adaptive)
	{
		uint64_t live = heap_allocated_bytes(ctx->app);
		if (live > 0)
		{
			uint64_t w = live;
			uint64_t cap = heap_capacity_bytes(ctx->app);
			if (cap > live && w > (cap - live) / 4) w = (cap - live) / 4;
			if (w > 256u * 1024 * 1024) w = 256u * 1024 * 1024;
			if (w < g_gc_watermark_base) w = g_gc_watermark_base;
			if (g_weak_dict_live && live < WEAK_DICT_SMALL_HEAP
			    && w > WEAK_DICT_WATERMARK) w = WEAK_DICT_WATERMARK;
			g_gc_watermark = w;
		}
	}
""", "\tif (!g_str_sweeping) gc_retarget(ctx);   // else when the freeing is done\n", 1),
    ("\tif (g_sweeping) gc_sweep_slice(ctx, 0);  // finish the in-flight sweep first\n", "\tgc_sweep_step(ctx, 1);  // finish the in-flight sweep first\n", 1),
    ("\tif (g_sweeping) gc_sweep_slice(ctx, 0);  // \"now\" means fully collected\n", "\tgc_sweep_step(ctx, 1);  // \"now\" means fully collected\n", 1),
    ("\tif (g_sweeping)\n\t{\n\t\t// A cycle is already in flight", "\tif (g_sweeping || g_str_sweeping)\n\t{\n\t\t// A cycle is already in flight", 1),
    ("\t\tgc_sweep_slice(ctx, g_gc_sweep_budget);\n\t\treturn;\n", "\t\tgc_sweep_step(ctx, 0);\n\t\treturn;\n", 1),
]
