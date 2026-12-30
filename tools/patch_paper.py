"""Bitmap pictures smooth instead of blocky (BBR_ART, sharp_art in settings.ini; unset or 1 = on, 0 = as in Flash).
- Every shape filled with a bitmap and every Bitmap object uses the smooth sampler, also where the game asked
  for hard dots. The 12 pictures inside the game are all drawn that way: paper, coins, bills and the rest.
- A few dark specks in the title's paper (picture 1591) and the shop's (1330) are covered as they are unpacked,
  each with the 7x7 dots 8 to its left, so the paper keeps its grain. Cracks and scratches are not in the list.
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
void bbr_art_fills(size_t bytes)
{
	uint32_t (*v)[4] = (uint32_t (*)[4]) shape_data;
	for (size_t k = 0; bbr_art_on() && k < bytes / 16; k++)
		if ((v[k][2] & 0xFEu) == 0x42u) v[k][2] &= ~2u;
}

'''

STEPS = {
    "src/avm2/avm2_cpu_raster.c": [
        (HEAD, RUN + HEAD),
        ("\t\ts_px[i] = d;   // a failed", "\t\tif (d != NULL) bbr_paper_clean(d, eb->width, eb->height);   // BBR_ART\n\t\ts_px[i] = d;   // a failed"),
    ],
    "src/avm2/avm2_display.c": [
        ("\trenderer_init(app, context);\n",
         "\t{ extern void bbr_art_fills(size_t); bbr_art_fills(app->shape_data_size); }   // BBR_ART\n"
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
