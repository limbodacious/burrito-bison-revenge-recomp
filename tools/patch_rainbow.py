"""The rainbow behind the bison: the game drops one flat striped block (sprite 23, shape 22) each step, and where the path
climbs or falls their edges made stairs. The same blocks are now drawn end to end: each reaches from its own place to the
next one's along a slightly evened path, so the stripes run on as one smooth ribbon. Only the drawing changes; colours,
width and how long it lasts are the game's. BBR_RIBBON=0: the blocks as they were. Applied to avm2_display.c after patch_wide."""
RIBBON = r'''// --- The rainbow's blocks as one ribbon (tools/patch_rainbow.py) ---------------
#define BBR_RIB_MOST 256
static void bbr_rib_even(double p[][2], int lo, int hi, int i, double* x, double* y)   // the path, evened over 5 places
{
	int k = i - lo < hi - i ? i - lo : hi - i;
	if (k > 2) k = 2;
	*x = *y = 0.0;
	for (int j = -k; j <= k; j++) { *x += p[i + j][0]; *y += p[i + j][1]; }
	*x /= 2 * k + 1; *y /= 2 * k + 1;
}
// How far past place i the blocks on both sides must reach for their outer edges to meet there, in twips.
static double bbr_rib_meet(double p[][2], int lo, int hi, int i)
{
	double x0, y0, x1, y1, x2, y2;
	if (i <= lo || i >= hi) return 0.0;
	bbr_rib_even(p, lo, hi, i - 1, &x0, &y0);
	bbr_rib_even(p, lo, hi, i, &x1, &y1);
	bbr_rib_even(p, lo, hi, i + 1, &x2, &y2);
	const double ax = x1 - x0, ay = y1 - y0, bx = x2 - x1, by = y2 - y1;
	const double turn = fabs(atan2(ax * by - ay * bx, ax * bx + ay * by));
	return fmin(899.0 * tan(fmin(turn, 1.5) / 2.0), 400.0);
}
static void bbr_ribbon(Avm2Context* ctx, const Avm2Object* obj, const Avm2DisplayObjectExt* ext, Mat* w)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_RIBBON"); on = !(e != NULL && *e == '0'); }
	Avm2Object* block = (Avm2Object*) ext->parent;
	if (!on || ext->char_id != 22 || block == NULL) return;
	const Avm2DisplayObjectExt* be = avm2_display_ext_of(ctx, block);
	const Avm2DisplayObjectExt* pe = be != NULL && be->char_id == 23 && be->parent != NULL ? avm2_display_ext_of(ctx, (Avm2Object*) be->parent) : NULL;
	if (pe == NULL) return;
	static double p[BBR_RIB_MOST][2];
	int n = 0, me = 0;
	const Mat own = avm2_drawn_matrix(block, be);
	const double det = own.a * own.d - own.b * own.c;
	if (fabs(det) < 1e-6) return;
	for (uint32_t i = 0; i < pe->render_len && n < BBR_RIB_MOST; i++)
	{
		Avm2Object* c = pe->render_list[i];
		const Avm2DisplayObjectExt* ce = c != NULL ? avm2_display_ext_of(ctx, c) : NULL;
		if (ce == NULL || ce->char_id != 23) continue;
		const Mat m = avm2_drawn_matrix(c, ce);
		int at = n++;
		if (c == block) me = at;
		for (; at > 0 && p[at - 1][0] > m.tx; at--)   // sorted from the oldest (left) to the newest
		{
			p[at][0] = p[at - 1][0]; p[at][1] = p[at - 1][1];
			if (me == at - 1 && c != block) me = at;
			else if (c == block) me = at - 1;
		}
		p[at][0] = m.tx; p[at][1] = m.ty;
	}
	int lo = me, hi = me;   // this block's own ribbon: an older one ends where there is a wide gap
	while (lo > 0 && p[lo][0] - p[lo - 1][0] < 1600.0) lo--;
	while (hi < n - 1 && p[hi + 1][0] - p[hi][0] < 1600.0) hi++;
	if (hi == lo) return;
	double x0, y0, x1, y1;
	const int s = me < hi ? me : hi - 1;   // the newest goes on the way the one before it went
	bbr_rib_even(p, lo, hi, s, &x0, &y0);
	bbr_rib_even(p, lo, hi, s + 1, &x1, &y1);
	double dx = x1 - x0, dy = y1 - y0, len = sqrt(dx * dx + dy * dy);
	if (len < 1.0) return;
	dx /= len; dy /= len;
	if (me == hi) { x0 = x1; y0 = y1; len = 210.0; }   // as far in front of its place as the shape reaches
	else
	{
		len += 30.0 + bbr_rib_meet(p, lo, hi, me + 1);   // 30: under the next one, so no seam shows
		const double back = bbr_rib_meet(p, lo, hi, me);
		x0 -= back * dx; y0 -= back * dy; len += back;
	}
	if (me == lo) { x0 -= 690.0 * dx; y0 -= 690.0 * dy; len += 690.0; }   // the end stays as long as it was
	// the shape is -690..210 long and -899..377 high, in twips
	const double k = len / 900.0;
	const Mat put = { dx * k, dy * k, -dy, dx, x0 + 690.0 * dx * k, y0 + 690.0 * dy * k };
	const Mat back = { own.d / det, -own.b / det, -own.c / det, own.a / det,
	                   (own.c * own.ty - own.d * own.tx) / det, (own.b * own.tx - own.a * own.ty) / det };
	const Mat parent = mat_mul(w, &back);
	*w = mat_mul(&parent, &put);
}

'''
def apply(rel, t):
    if rel.replace("\\", "/").split("/")[-1] != "avm2_display.c": return t
    a = "\t\tMat bbr_w = draw_world;\n"
    b = "\t\tif (bbr_wide_shape(ctx, obj, ext, &bbr_w, alpha)) avm2_render_shape("
    assert t.count(a + b) == 1, "patch_rainbow: the shape's drawing"
    t = t.replace(a + b, a + "\t\tbbr_ribbon(ctx, obj, ext, &bbr_w);\n" + b)
    f = "static Mat avm2_drawn_matrix(const Avm2Object* obj, const Avm2DisplayObjectExt* ext)\n{\n\treturn obj == g_avm2_flat_root ? mat_identity() : ext_matrix(ext);\n}\n\n"
    assert t.count(f) == 1, "patch_rainbow: avm2_drawn_matrix"
    return t.replace(f, f + RIBBON)
