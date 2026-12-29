"""Makes the HIGH scan (hqs_*) cheaper for the graphics card without changing a pixel. A band is one quad whose
fragment stage loops over the spans of its row in every pixel, also where nothing is to be counted: inside a shape
(one item covers all 16 sub-pixels) and in its holes (nothing covers any). Where such a rect is large enough, it is
taken out of the band: the inside becomes a plain rect of the same colour, as hqs_compose makes them, the hole is
not drawn, and what is left around it becomes smaller bands. Gradients keep their bands (per item): where the walk
of a ramp starts depends on the spans it can see. BBR_SCAN=old: as before."""

CODE = r'''// patch_scan.py: the large rects of a band where there is nothing to count.
#define HQS_LEAN_AREA 1024   // px: less is not worth up to five more quads
#define HQS_LEAN_SIDE 16     // px
static unsigned hqs_lean_taken = 0;   // rects taken out so far
static int hqs_lean_table = 0;   // the pieces of a band with a table keep one: it paints the colour in whole levels
static int hqs_lean_on(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_SCAN"); on = !(e != NULL && strcmp(e, "old") == 0); }
	return on;
}

static int hqs_band(const WebGPURenderContext* ctx, const HqsItem* it, u32 m, int x0, int x1, int y0, int y1, int zero);

// The item that covers sub-columns [X, X + 4) in all 4 sub-rows of pixel row y; -1 = none touches them,
// -2 = anything else. No span may begin or end inside them.
static int hqs_lean_item(const HqsItem* it, const u32* who, u32 g, int X, int y)
{
	int own = -2;
	for (int s = 4 * y; s < 4 * y + 4; s++)
	{
		int at = -1;
		for (u32 j = 0; at < 0 && j < g; j++)
		{
			const HqsRow w = hqs_cut(&it[who[j]], s, X, X + 4);
			if (w.a < w.b) at = (int) who[j];
		}
		if (s != 4 * y && at != own) return -2;
		own = at;
	}
	return own;
}

// Paints the band [x0, x1) x [y0, y1) in pieces around such a rect. -1 = there is none: paint it as it is.
static int hqs_lean(const WebGPURenderContext* ctx, const HqsItem* it, u32 m, const u32* who, u32 g, int table,
                    int x0, int x1, int y0, int y1, int zero)
{
	static uint64_t* bit = NULL; static size_t bit_cap = 0;   // sub-columns where a span begins or ends
	const int w = x1 - x0, h = y1 - y0;
	if (w < HQS_LEAN_SIDE || (int64_t) w * h < HQS_LEAN_AREA) return -1;
	const size_t words = (size_t) (4 * w) / 64 + 1;
	HQS_GROW(bit, bit_cap, words);
	memset(bit, 0, words * sizeof(uint64_t));
	for (u32 j = 0; j < g; j++)
	{
		const HqsItem* e = &it[who[j]];
		const int a = e->y0 > 4 * y0 ? e->y0 : 4 * y0, z = e->y0 + e->rows < 4 * y1 ? e->y0 + e->rows : 4 * y1;
		for (int y = a; y < z; y++)
		{
			const HqsRow r = hqs_cut(e, y, 4 * x0, 4 * x1);
			for (u32 u = r.a; u < r.b; u++)
			{
				const int p = hqs_sub[u].x0 - 4 * x0, q = hqs_sub[u].x1 - 4 * x0;
				if (p > 0 && p < 4 * w) bit[p >> 6] |= 1ull << (p & 63);
				if (q > 0 && q < 4 * w) bit[q >> 6] |= 1ull << (q & 63);
			}
		}
	}
	// The widest run of px columns [a, b) with no such place inside: each sub-row is one thing across it.
	int a = 0, b = 0, last = 0;
	for (size_t i = 0; i <= words; i++)
		for (uint64_t v = i < words ? bit[i] : 1; v != 0; v &= v - 1)
		{
			const int at = i < words ? (int) (64 * i) + __builtin_ctzll(v) : 4 * w;
			if ((at >> 2) - ((last + 3) >> 2) > b - a) { a = (last + 3) >> 2; b = at >> 2; }
			last = at;
		}
	// The longest run of rows [ra, rb) that are the same thing there.
	int ra = 0, rb = 0, own = -2;
	if (b - a >= HQS_LEAN_SIDE)
	{
		const int X = 4 * (x0 + a);
		for (int y = y0, from = y0, was = -2; y <= y1; y++)
		{
			const int now = y < y1 ? hqs_lean_item(it, who, g, X, y) : -2;
			if (now == was) continue;
			if (was != -2 && y - from > rb - ra) { ra = from; rb = y; own = was; }
			from = y; was = now;
		}
	}
	const int saved = hqs_lean_table;
	int ok;
	hqs_lean_table = table;
	if ((int64_t) (b - a) * (rb - ra) < HQS_LEAN_AREA)
	{
		// Fewer rows have fewer span ends to get in the way.
		if (h < 2 * HQS_LEAN_SIDE) { hqs_lean_table = saved; return -1; }
		const int ym = y0 + h / 2;
		const size_t vn = hqs_vn, rn = hqs_rn;
		const unsigned taken = hqs_lean_taken;
		ok = hqs_band(ctx, it, m, x0, x1, y0, ym, zero) && hqs_band(ctx, it, m, x0, x1, ym, y1, zero);
		// nothing came out of either half: one band costs less than the pieces
		if (ok && taken == hqs_lean_taken) { hqs_vn = vn; hqs_rn = rn; hqs_lean_table = saved; return -1; }
		hqs_lean_table = saved;
		return ok;
	}
	ok = 1;
	hqs_lean_taken++;
	if (own >= 0)
	{
		const HqsItem* e = &it[own];
		if (table)   // the colour itself, as the shader makes it from the table
		{
			const float* c = hqs_color(ctx, e->sy & 0xFFFFu);
			u32 rgba = 0xFF000000u;
			for (int p = 0; c != NULL && p < 3; p++) rgba |= (u32) (c[p] * 255.0f + 0.5f) << (8 * p);
			ok = hqs_rect(x0 + a, ra, x0 + b, rb, 0x80001u | hqs_layer, rgba);
		}
		else ok = hqs_rect(x0 + a, ra, x0 + b, rb, (e->sx & 0xFFFFFu & ~0x26000u) | 0x80000u | hqs_layer, e->sy);
	}
	if (ok && ra > y0) ok = hqs_band(ctx, it, m, x0, x1, y0, ra, zero);
	if (ok && a > 0) ok = hqs_band(ctx, it, m, x0, x0 + a, ra, rb, zero);
	if (ok && b < w) ok = hqs_band(ctx, it, m, x0 + b, x1, ra, rb, zero);
	if (ok && rb < y1) ok = hqs_band(ctx, it, m, x0, x1, rb, y1, zero);
	hqs_lean_table = saved;
	return ok;
}

// Makes the band of the pixels [x0, x1) x [y0, y1); the spans are stored from
'''

CLIP = r'''// patch_scan.py: where item q has spans inside the band, px. A pixel outside is one it throws away.
static u32 hqs_item_box(const HqsItem* q, int x0, int x1, int y0, int y1, int* box)
{
	u32 slots = 0;
	int l = 4 * x1, r = 4 * x0, t = 4 * y1, b = 4 * y0;
	const int a = q->y0 > 4 * y0 ? q->y0 : 4 * y0, z = q->y0 + q->rows < 4 * y1 ? q->y0 + q->rows : 4 * y1;
	for (int y = a; y < z; y++)
	{
		const HqsRow w = hqs_cut(q, y, 4 * x0, 4 * x1);
		if (w.a >= w.b) continue;
		if (w.b - w.a > slots) slots = w.b - w.a;
		if (hqs_sub[w.a].x0 < l) l = hqs_sub[w.a].x0;
		if (hqs_sub[w.b - 1].x1 > r) r = hqs_sub[w.b - 1].x1;
		if (y < t) t = y;
		b = y + 1;
	}
	if (!slots) return 0;
	box[0] = l > 4 * x0 ? l >> 2 : x0;
	box[1] = r < 4 * x1 ? (r + 3) >> 2 : x1;
	box[2] = t >> 2;
	box[3] = (b + 3) >> 2;
	return slots;
}

// Makes the band of the pixels [x0, x1) x [y0, y1); the spans are stored from
'''

# the band as patch_win leaves it -> one header per item
BOXES = [
    # Count slots and find each item's bounds in the same walk over its rows.
    ("\tfor (u32 i = 0; i < m && k <= HQS_SLOTS_MAX; i++)\n\t{\n\t\tu32 c = 0;\n",
     "\tint boxes[HQS_SLOTS_MAX + 1][4];\n"
     "\tconst int clip_items = hqs_per_item && hqs_lean_on();\n"
     "\tfor (u32 i = 0; i < m && k <= HQS_SLOTS_MAX; i++)\n\t{\n\t\tu32 c = 0;\n"
     "\t\tif (clip_items) c = hqs_item_box(&it[i], x0, x1, y0, y1, boxes[g]);\n"
     "\t\telse\n\t\t{\n"),
    ("\t\t\tif (w.b - w.a > c) c = w.b - w.a;\n\t\t}\n\t\tif (c == 0) continue;\n",
     "\t\t\tif (w.b - w.a > c) c = w.b - w.a;\n\t\t}\n\t\t}\n\t\tif (c == 0) continue;\n"),
    ("\tHQS_GROW(hqs_r, hqs_rcap, 4 * (hqs_rn + step + (size_t) h * k));\n",
     "\tconst u32 heads = clip_items ? g : 1;\n"
     "\tHQS_GROW(hqs_r, hqs_rcap, 4 * (hqs_rn + (size_t) heads * step + (size_t) h * k));\n"),
    ("\t\tif (!hqs_rect(x0, y0, x1, y1, (q->sx & 0xFFFFFu & ~0x26000u) | HQS_BAND | hqs_layer | (hqs_per_item ? j << 20 : 0u), (u32) hqs_rn)) return 0;\n",
     "\t\tint box[4] = { x0, x1, y0, y1 };\n"
     "\t\tu32 head = (u32) hqs_rn;\n"
     "\t\tif (heads > 1)\n"
     "\t\t{\n"
     "\t\t\tmemcpy(box, boxes[j], sizeof(box));\n"
     "\t\t\tu32 rows_at = (heads - j) * step + (u32) (box[2] - y0) * k;   // from this header to its first row\n"
     "\t\t\tif (rows_at > 0x7FFFu) { box[2] = y0; box[3] = y1; rows_at = (heads - j) * step; }\n"
     "\t\t\tu32* c = hqs_r + 4 * (hqs_rn + (size_t) j * step);\n"
     "\t\t\tif (j != 0) memcpy(c, hqs_r + 4 * hqs_rn, (size_t) step * 16);\n"
     "\t\t\tc[2] = (u32) (box[1] - box[0]) | (u32) (box[3] - box[2]) << 16;\n"
     "\t\t\tc[3] = (u32) (4 * box[0] - zero) | rows_at << 17;\n"
     "\t\t\thead += j * step;\n"
     "\t\t}\n"
     "\t\tif (!hqs_rect(box[0], box[2], box[1], box[3], (q->sx & 0xFFFFFu & ~0x26000u) | HQS_BAND | hqs_layer | (hqs_per_item ? j << 20 : 0u), head)) return 0;\n"),
    ("\tmemset(d, 0, (size_t) h * k * 16);\n",
     "\td = hqs_r + 4 * (hqs_rn + (size_t) heads * step);   // the rows, after all headers\n"
     "\tmemset(d, 0, (size_t) h * k * 16);\n"),
    ("\thqs_rn += step + (size_t) h * k;\n", "\thqs_rn += (size_t) heads * step + (size_t) h * k;\n"),
]

STEPS = [
    ("// Makes the band of the pixels [x0, x1) x [y0, y1); the spans are stored from\n", CODE),
    ("\tconst int table = g > 1 || hqs_per_item;   // a single item keeps its own colour, alpha included\n",
     "\tconst int table = g > 1 || hqs_per_item || hqs_lean_table;   // a single item keeps its own colour, alpha included\n"
     "\tif (!hqs_per_item && hqs_lean_on())\n"
     "\t{\n"
     "\t\tconst int done = hqs_lean(ctx, it, m, who, g, table, x0, x1, y0, y1, zero);\n"
     "\t\tif (done >= 0) return done;\n"
     "\t}\n"),
]


def apply(text):
    text = text.replace("// Makes the band of the pixels [x0, x1) x [y0, y1); the spans are stored from\n", CLIP, 1)
    for old, new in BOXES + STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
