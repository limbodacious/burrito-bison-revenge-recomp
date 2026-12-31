"""Bitmap pictures smooth instead of blocky (BBR_ART, sharp_art in settings.ini; unset or 1 = on, 0 = as in Flash).
- Every shape filled with a bitmap and every Bitmap object uses the smooth sampler, also where the game asked
  for hard dots. The 12 pictures inside the game are all drawn that way: paper, coins, bills and the rest.
- A few dark specks in the title's paper (picture 1591) and the shop's (1330) are covered as they are unpacked,
  each with the 7x7 dots 8 to its left, so the paper keeps its grain. Cracks and scratches are not in the list.
- They are also drawn larger at start (winport/win_art.c): the nine flat-colour ones 3 times, the papers twice, on
  all processor threads. The matrix of each fill shrinks by as much, so place and size stay. No matrix is shared
  between two pictures. Fullscreen 1920x1080 shows 2.25 dots per unit of the stage.
Only pictures in memory change; no art is stored here. The two papers are known by their sizes, which no other
picture has. A tile still wraps: the smooth sampler for repeating fills reads the other side at the seam. Nothing
can bleed in from a neighbour: each picture has its own layer. A Bitmap object at exactly the screen's size keeps
its own setting (smooth == 2 below), so a picture copied 1:1 is not softened. Pictures that hold cached drawings
(patch_sprites.py, patch_layer.py, patch_keep.py) are not touched.
tools/patch_win.py calls apply(rel, text) on every runtime file and on render_webgpu.c, last."""

HEAD = "const uint8_t* avm2_cpu_raster_embedded_rgba(uint32_t i, uint32_t* out_w, uint32_t* out_h)\n{\n"
RUN = r'''// --- BBR_ART (tools/patch_paper.py) ------------------------------------------
int bbr_art_on(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_ART"); on = !(e != NULL && e[0] == '0'); }
	return on;
}
static void bbr_paper_clean(uint8_t* px, uint32_t w, uint32_t h)
{
	static const uint16_t specks[][3] = { { 1, 36, 472 }, { 1, 637, 284 },
		{ 2, 906, 426 }, { 2, 51, 693 }, { 2, 111, 9 }, { 2, 902, 9 }, { 2, 963, 164 }, { 2, 963, 684 },
		{ 2, 612, 728 }, { 2, 430, 287 }, { 2, 819, 136 }, { 2, 242, 317 }, { 2, 919, 464 }, { 2, 518, 539 } };
	const int which = !bbr_art_on() ? 0 : w == 720 && h == 481 ? 1 : w == 1024 && h == 768 ? 2 : 0;
	for (size_t i = 0; which && i < sizeof(specks) / sizeof(specks[0]); i++)
		for (uint32_t y = specks[i][2] - 3u; specks[i][0] == which && y <= specks[i][2] + 3u; y++)
			memcpy(px + ((size_t) y * w + specks[i][1] - 3) * 4, px + ((size_t) y * w + specks[i][1] - 11) * 4, 7 * 4);
}
// The fills marked unsmoothed, 0x42 (tiled) and 0x43 (clipped), become 0x40 and 0x41. Once, before the shapes go
// to the graphics chip.
static uint8_t bbr_art_up[32], bbr_art_tiled[32];   // how many times larger; 1 = some fill repeats it
static const uint8_t** bbr_art_px;                    // the unpacked pictures, s_px below
static void bbr_art_one(void* arg, int i)
{
	extern uint8_t* bbr_art_enlarge(const uint8_t*, int, int, int);
	extern uint8_t* bbr_art_photo(const uint8_t*, int, int);
	uint32_t w, h;
	const uint8_t* px = (uint32_t) i >= avm2_generated_bitmap_count || avm2_generated_bitmaps[i].z_len ? avm2_cpu_raster_embedded_rgba((uint32_t) i, &w, &h) : NULL;
	(void) arg;
	if (px == NULL) return;
	extern void bbr_art_edges(uint8_t*, int, int);
	bbr_art_edges((uint8_t*) px, (int) w, (int) h);
	uint8_t* big = bbr_art_enlarge(px, (int) w, (int) h, bbr_art_tiled[i]);
	int up = 3;
	if (big == NULL) { big = bbr_art_photo(px, (int) w, (int) h); up = 3; }
	if (big == NULL) return;
	free((void*) px);
	bbr_art_px[i] = big; bbr_art_up[i] = (uint8_t) up;
}
// shapes and mats: the tables that are drawn from. With the intro joined on they are copies, not shape_data and uninv_mat_data.
void bbr_art_fills(void* shapes, size_t bytes, float* mat, size_t mat_bytes, size_t pictures)   // the intro's pictures come after the game's
{
	extern void bbr_jobs(int, void (*)(void*, int), void*);
	uint32_t (*v)[4] = (uint32_t (*)[4]) shapes;
	static uint8_t of[65536];   // the picture a matrix places, plus 1
	const uint32_t mats = (uint32_t) (mat_bytes / 64);
	const int n = pictures < 32 ? (int) pictures : 32;
	if (!bbr_art_on()) return;
	for (size_t k = 0; k < bytes / 16; k++)
	{
		if ((v[k][2] & 0xFCu) != 0x40u) continue;
		const uint32_t i = v[k][3] & 0xFFFFu, m = v[k][3] >> 16;
		if ((v[k][2] & 0xFEu) == 0x42u) v[k][2] &= ~2u;
		if (i >= (uint32_t) n || m >= mats) continue;
		of[m] = (uint8_t) (i + 1);
		if (!(v[k][2] & 1u)) bbr_art_tiled[i] = 1;
	}
	uint32_t w, h;
	if (n == 0 || avm2_cpu_raster_embedded_rgba((uint32_t) n - 1, &w, &h) == NULL || bbr_art_px == NULL) return;   // makes the list
	bbr_jobs(n, bbr_art_one, NULL);
	for (uint32_t m = 0; m < mats; m++)
	{
		const int up = of[m] ? bbr_art_up[of[m] - 1] : 0;
		for (int k = 0; up > 1 && k < 8; k++) if ((k & 3) < 2) mat[m * 16 + k] /= (float) up;
	}
	if (getenv("BBR_ART_LOG") != NULL)
		for (int i = 0; i < n; i++)
		{
			const uint32_t up = bbr_art_up[i] ? bbr_art_up[i] : 1;
			if (avm2_cpu_raster_embedded_rgba((uint32_t) i, &w, &h) != NULL) fprintf(stderr, "art: picture %d, %u x %u, %u times larger\n", i, w / up, h / up, up);
		}
}

'''

STEPS = {
    "src/avm2/avm2_cpu_raster.c": [
        (HEAD, "const uint8_t* avm2_cpu_raster_embedded_rgba(uint32_t i, uint32_t* out_w, uint32_t* out_h);\n" + RUN + HEAD),
        ("\t*out_w = eb->width; *out_h = eb->height;\n\tif (eb->z_len == 0) return eb->rgba;\n",
         "\tconst uint32_t up = i < 32 && bbr_art_up[i] ? bbr_art_up[i] : 1;   // BBR_ART\n"
         "\t*out_w = eb->width * up; *out_h = eb->height * up;\n\tif (eb->z_len == 0) return eb->rgba;\n"),
        ("\t\ts_px = grown; s_n = cap;\n", "\t\ts_px = grown; s_n = cap; bbr_art_px = s_px;   // BBR_ART\n"),
        ("\t\ts_px[i] = d;   // a failed", "\t\tif (d != NULL) bbr_paper_clean(d, eb->width, eb->height);   // BBR_ART\n\t\ts_px[i] = d;   // a failed"),
    ],
    "src/avm2/avm2_display.c": [
        ("\trenderer_init(app, context);\n",
         "\t{ extern void bbr_art_fills(void*, size_t, float*, size_t, size_t); bbr_art_fills(app->shape_data, app->shape_data_size, (float*) app->uninv_mat_data, app->uninv_mat_data_size, app->bitmap_count); }   // BBR_ART\n"
         "\trenderer_init(app, context);\n"),
        ("static Avm2Object* g_avm2_flat_root;\nstatic void avm2_render_bitmap(",
         "static Avm2Object* g_avm2_flat_root;\nextern int bbr_art_on(void);   // BBR_ART\nstatic void avm2_render_bitmap("),
        # 2 = smooth, though the game did not ask for it
        ("\t\trenderer_draw_bitmap_object(context, px, pw, ph, ext->smoothing, BITMAP_KIND_AVM2,\n",
         "\t\trenderer_draw_bitmap_object(context, px, pw, ph, ext->smoothing ? 1 : bbr_art_on() ? 2 : 0, BITMAP_KIND_AVM2,\n"),
    ],
    "render_webgpu.c": [
        ("\t\t\tif (copied || (fabs(fx) < 1e-3 && fabs(fy) < 1e-3))\n",
         "\t\t\tif (copied || smooth == 2 || (fabs(fx) < 1e-3 && fabs(fy) < 1e-3))   // BBR_ART: 1:1 stays sharp\n"),
    ],
}

def apply(rel, text):
    for old, new in STEPS.get(rel, []):
        assert text.count(old) == 1, f"{rel}: {text.count(old)} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
