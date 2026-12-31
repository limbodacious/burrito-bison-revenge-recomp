// Widescreen, the window's side (tools/patch_wide.py draws it). BBR_WIDE=1: the picture is 16:9. The game
// still thinks its stage is 720 wide, so play and results stay as they are; about 67 more units are seen
// on each side. Screens made for 720 have their own backgrounds drawn wider (tools/patch_wide.py).
// BBR_WIDE=2 also says why a picture does not count as flying.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>

int bbr_wide_fly;   // set for each picture drawn: 1 = the sides show the world
int bbr_wide_right; // the same: 1 = the shop's bell is out on the right side, and can be clicked there

float bbr_wide_hot[8][4];   // buttons out on the right side, places on the stage: x, y, x, y
int bbr_wide_hot_n;

int bbr_wide_on(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_WIDE"); on = e != NULL ? atoi(e) : 0; if (on < 0) on = 0; }
	return on;
}

float bbr_wide_aspect(void) { return bbr_wide_on() ? 16.0f / 9.0f : 1.5f; }
int bbr_wide_width(int h) { return (h * 16 + 8) / 9; }

// the largest 16:9 picture the window holds, in the middle. 0: none fits
int bbr_wide_layout(const RECT* c, RECT* r)
{
	int w = c->right, h = (w * 9 + 8) / 16;
	if (h > c->bottom) { h = c->bottom; w = (h * 16 + 4) / 9; if (w > c->right) w = c->right; }
	if (w < 1 || h < 1) return 0;
	r->left = (c->right - w) / 2;
	r->top = (c->bottom - h) / 2;
	r->right = r->left + w;
	r->bottom = r->top + h;
	return 1;
}

// x: a place in the window, the picture from `left`, w x h. *px: the place on the stage. `in`: it is on
// the picture. The filled-in sides count as beside the picture, so nothing parked there can be clicked;
// while flying a click there is a click at the stage's edge.
int bbr_wide_map(float x, float left, float w, float h, int stage_w, int stage_h, float* px, float py, int in)
{
	const float seen = (float) stage_h * w / h;   // stage units across the picture
	*px = (x - left) * seen / w - (seen - (float) stage_w) / 2.0f;
	if (!in) return 0;
	if (*px >= 0.0f && *px < (float) stage_w) return 1;
	if (bbr_wide_right && *px >= 0.0f) return 1;
	for (int i = 0; i < bbr_wide_hot_n; i++)
		if (*px >= bbr_wide_hot[i][0] && *px <= bbr_wide_hot[i][2] && py >= bbr_wide_hot[i][1] && py <= bbr_wide_hot[i][3]) return 1;
	if (!bbr_wide_fly) return 0;
	*px = *px < 0.0f ? 0.5f : (float) stage_w - 0.5f;
	return 1;
}
