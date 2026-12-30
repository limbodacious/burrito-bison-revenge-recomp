// The brown box behind the shop's [adult swim] games button. It has no name in the game: it is one outline in the
// shop's background drawing (shape 1787). It is shrunk to a point, both in the outline the renderer fills and in
// the triangles, before the game starts. BBR_SHOW_ASLOGO=1 keeps it, like the button itself; unset, it follows
// BBR_MONEY_BUTTON (tools/patch_shop.py).
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>
#include <string.h>

extern unsigned shape_data[][4];   // x, y (floats, twips), fill kind, colour number
extern float path_data[][3];       // command (5 move, 2 line, 3 curve control, 4 curve end), x, y

#define SHAPE_FROM 6845715   // tagDefineShape(..., CHARID(1787), 6845715, 5415, ...) in the generated tagMain.c
#define SHAPE_COUNT 5415
#define PATH_FROM 1583409    // ng_record_char_path(CHARID(1787), 1583409, 1462)
#define BOX_PATH_FIRST 1391  // the box's records within it: its move, then its lines and curves
#define BOX_PATH_END 1461
#define BOX_COLOUR 17188     // shared with one patch at the top left, which the BOX_LEFT test leaves alone
#define BOX_LEFT (1150 * 20.0f)

static int logo_shown(void)
{
	const char* v = getenv("BBR_SHOW_ASLOGO");
	if (v == NULL) v = getenv("BBR_MONEY_BUTTON");
	return v != NULL && v[0] == '1';
}

// After win_settings.c (102) has read settings.ini.
__attribute__((constructor)) static void win_hidebox(void)
{
	if (logo_shown()) return;
	DWORD was;
	float (*p)[3] = path_data + PATH_FROM;
	// Only if the drawing is still the one these numbers were read from.
	if (p[BOX_PATH_FIRST][0] == 5.0f && p[BOX_PATH_END][0] == 0.0f && p[BOX_PATH_FIRST][1] > BOX_LEFT
	    && VirtualProtect(p + BOX_PATH_FIRST, (BOX_PATH_END - BOX_PATH_FIRST) * sizeof(p[0]), PAGE_READWRITE, &was))
	{
		for (int i = BOX_PATH_FIRST + 1; i < BOX_PATH_END; i++) memcpy(&p[i][1], &p[BOX_PATH_FIRST][1], 8);
		VirtualProtect(p + BOX_PATH_FIRST, (BOX_PATH_END - BOX_PATH_FIRST) * sizeof(p[0]), was, &was);
	}
	if (!VirtualProtect(shape_data + SHAPE_FROM, SHAPE_COUNT * sizeof(shape_data[0]), PAGE_READWRITE, &was)) return;
	for (int i = 0; i < SHAPE_COUNT; i += 3)
	{
		unsigned (*t)[4] = shape_data + SHAPE_FROM + i;
		int box = 1;
		for (int k = 0; k < 3; k++)
		{
			float x;
			memcpy(&x, &t[k][0], 4);
			box &= t[k][2] == 0 && t[k][3] == BOX_COLOUR && x > BOX_LEFT;
		}
		if (!box) continue;
		memcpy(t[1], t[0], 8);
		memcpy(t[2], t[0], 8);
	}
	VirtualProtect(shape_data + SHAPE_FROM, SHAPE_COUNT * sizeof(shape_data[0]), was, &was);
}
