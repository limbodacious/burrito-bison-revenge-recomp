// The window's size and fullscreen. The picture keeps the game's 3:2 shape and is drawn at its real size
// (tools/patch_scale.py) into a child window in the middle of the game's window; what is left is black.
//
//   F11, Alt+Enter   fullscreen and back
//   F9               the next size: 720x480, 1080x720, 1440x960, ..., the largest the screen holds
//   window edge      drag to any size, the shape stays
//
// The choice is kept in window.ini beside the program. Test runs neither read nor write it; in one,
// BBR_WINDOW=1440x960 or BBR_WINDOW=full sets the window, BBR_BIGSCREEN=1 puts it on the largest monitor.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "win_files.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>

// widescreen (win_wide.c); all of it does nothing unless BBR_WIDE
extern int bbr_wide_on(void);
extern float bbr_wide_aspect(void);
extern int bbr_wide_width(int h);
extern int bbr_wide_layout(const RECT* c, RECT* r);
extern int bbr_wide_map(float x, float left, float w, float h, int stage_w, int stage_h, float* px, float py, int in);

static SDL_Window* win;
static HWND parent, child;   // child: the picture
static RECT view;            // where the picture is, in the window's pixels
static int repaint = 1;      // the black around it
static int keep;             // 0: a test run, window.ini is left alone
static int kept_w = 720, kept_h = 480, kept_full;
static wchar_t ini[1024];

// The largest 3:2 picture the window holds, in the middle. 0: minimized, leave all as it is.
static int layout(RECT* r)
{
	RECT c;
	if (IsIconic(parent) || !GetClientRect(parent, &c)) return 0;
	const char* paint = getenv("BBR_PAINT_FOR");   // the build paints the start pictures in a window that is not shown
	long pw = 0, ph = 0;
	if (paint != NULL && sscanf(paint, "%5ldx%5ld", &pw, &ph) == 2 && pw >= 480 && ph >= 320) SetRect(&c, 0, 0, pw, ph);
	if (bbr_wide_on()) return bbr_wide_layout(&c, r);
	const int k = SDL_min(c.right / 3, c.bottom / 2);
	if (k < 1) return 0;
	r->left = (c.right - 3 * k) / 2;
	r->top = (c.bottom - 2 * k) / 2;
	r->right = r->left + 3 * k;
	r->bottom = r->top + 2 * k;
	return 1;
}

// OpenGL, fullscreen: a picture that covers the whole screen (only widescreen does) may be shown by the driver past
// Windows, straight from its own buffers. Suspected of the flicker of 2026-12-30, not proven. So the window of the
// picture starts one row lower; the picture keeps its size and place, only its top row is not seen (OpenGL puts it in
// from the bottom left). BBR_GL_COVER=1: the whole screen.
// With renderer = auto the choice falls on OpenGL after the window is made (tools/patch_freezefix.py): g_win_gl says so then.
extern int g_win_gl;
static int use_gl(void) { const char* e = getenv("BBR_GPU"); return g_win_gl || (e != NULL && !strcmp(e, "gl")); }
static void place(void)
{
	RECT c;
	const char* e = getenv("BBR_GL_COVER");
	const int cut = use_gl() && !(e != NULL && *e == '1') && (SDL_GetWindowFlags(win) & SDL_WINDOW_FULLSCREEN) && GetClientRect(parent, &c)
	    && view.left <= 0 && view.top <= 0 && view.right >= c.right && view.bottom >= c.bottom;
	MoveWindow(child, view.left, view.top + cut, view.right - view.left, view.bottom - view.top - cut, FALSE);
}

static int first = 1;   // the picture's window has not been painted black yet
// black all around the picture (the child is clipped out of it)
void win_window_paint(void)
{
	if (child == NULL) return;
	static HGDIOBJ black;
	if (black == NULL)
	{
		HMODULE gdi = LoadLibraryExA("gdi32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);   // not among the libraries the program is linked with
		HGDIOBJ (WINAPI *stock)(int) = gdi ? (void*) GetProcAddress(gdi, "GetStockObject") : NULL;
		if (stock == NULL) return;
		black = stock(BLACK_BRUSH);
	}
	RECT c;
	HDC dc = GetDC(parent);
	if (dc == NULL) return;
	if (GetClientRect(parent, &c)) FillRect(dc, &c, (HBRUSH) black);
	ReleaseDC(parent, dc);
	// the picture has no background of its own: until its first frame it showed what was on the screen
	// before, a white line where the narrower window's edge had been
	if (!first || (dc = GetDC(child)) == NULL) return;
	first = 0;
	if (GetClientRect(child, &c)) FillRect(dc, &c, (HBRUSH) black);
	ReleaseDC(child, dc);
}

// Moves the picture to where the window now has it. *w, *h: its size, left alone while minimized.
void win_window_frame(int* w, int* h)
{
	if (child == NULL) return;
	RECT r;
	if (!layout(&r)) return;
	if (memcmp(&r, &view, sizeof(r)) != 0)
	{
		view = r;
		place();
		repaint = 1;
	}
	if (repaint) { win_window_paint(); repaint = 0; }
	*w = view.right - view.left;
	*h = view.bottom - view.top;
}

// A place in the window (SDL's mouse coordinates, pixels on Windows) as a place on the game's stage.
// 0: it is in the black.
int win_window_to_stage(float x, float y, int stage_w, int stage_h, float* px, float* py)
{
	RECT r = view;
	if (child == NULL)   // the picture is stretched over the whole window
	{
		int w = 0, h = 0;
		SDL_GetWindowSize(win, &w, &h);
		SetRect(&r, 0, 0, w > 0 ? w : stage_w, h > 0 ? h : stage_h);
	}
	if (r.right <= r.left || r.bottom <= r.top) { *px = *py = 0; return 0; }
	*px = (x - (float) r.left) * (float) stage_w / (float) (r.right - r.left);
	*py = (y - (float) r.top) * (float) stage_h / (float) (r.bottom - r.top);
	const int in = x >= (float) r.left && x < (float) r.right && y >= (float) r.top && y < (float) r.bottom;
	if (!bbr_wide_on()) return in;
	return bbr_wide_map(x, (float) r.left, (float) (r.right - r.left), (float) (r.bottom - r.top), stage_w, stage_h, px, *py, in);
}

static int is_full(void) { return (SDL_GetWindowFlags(win) & SDL_WINDOW_FULLSCREEN) != 0; }

static void save(void)
{
	const SDL_WindowFlags f = SDL_GetWindowFlags(win);
	int w = kept_w, h = kept_h;
	const int full = (f & SDL_WINDOW_FULLSCREEN) != 0;
	if (!(f & (SDL_WINDOW_FULLSCREEN | SDL_WINDOW_MAXIMIZED | SDL_WINDOW_MINIMIZED))) {
		SDL_GetWindowSize(win, &w, &h);
		if (bbr_wide_on()) w = h * 3 / 2;
	}
	if (!keep || (w == kept_w && h == kept_h && full == kept_full)) return;
	kept_w = w; kept_h = h; kept_full = full;
	FILE* o = bbr_open(ini, "w");
	if (o == NULL) return;
	fprintf(o, "size=%dx%d\nfullscreen=%d\n", w, h, full);
	fclose(o);
}

// The largest 3:2 size a window can have on the screen it is on, with its title bar.
static void largest(SDL_Rect* screen, int* top, int* w, int* h)
{
	int t = 0, l = 0, b = 0, r = 0;
	if (!SDL_GetDisplayUsableBounds(SDL_GetDisplayForWindow(win), screen)) { screen->x = screen->y = 0; screen->w = 720; screen->h = 520; }
	SDL_GetWindowBordersSize(win, &t, &l, &b, &r);
	const int k = SDL_max(1, SDL_min((screen->w - l - r) / 3, (screen->h - t - b) / 2));
	*top = t;
	*w = 3 * k;
	*h = 2 * k;
	if (bbr_wide_on())
	{
		const int n = SDL_max(1, SDL_min((screen->w - l - r) / 16, (screen->h - t - b) / 9));
		*w = 16 * n;
		*h = 9 * n;
	}
}

static void set_size(int w, int h)
{
	SDL_Rect screen;
	int top, mw, mh;
	if (SDL_GetWindowFlags(win) & SDL_WINDOW_MAXIMIZED) { SDL_RestoreWindow(win); SDL_SyncWindow(win); }
	largest(&screen, &top, &mw, &mh);
	if (w > mw || h > mh) { w = mw; h = mh; }
	SDL_SetWindowSize(win, w, h);
	// in the middle, the title bar never above the screen
	SDL_SetWindowPosition(win, screen.x + (screen.w - w) / 2, screen.y + top + SDL_max(0, (screen.h - top - h) / 2));
	SDL_SyncWindow(win);
}

void win_window_step(void)
{
	if (win == NULL || is_full()) return;
	SDL_Rect screen;
	int top, mw, mh, cw = 0, ch = 0;
	largest(&screen, &top, &mw, &mh);
	SDL_GetWindowSize(win, &cw, &ch);
	if (bbr_wide_on())   // the same heights: 480, 720, 960, ...
	{
		int n = 480;
		while (bbr_wide_width(n) <= cw + 1) n += 240;
		if (SDL_GetWindowFlags(win) & SDL_WINDOW_MAXIMIZED) n = 480;
		if (bbr_wide_width(n) <= mw) set_size(bbr_wide_width(n), n);
		else if (cw < mw) set_size(mw, mh);
		else set_size(bbr_wide_width(480), 480);
		save();
		return;
	}
	int k = 240;   // 3k x 2k: 720x480, then half as much again each time
	while (3 * k <= cw) k += 120;
	if (SDL_GetWindowFlags(win) & SDL_WINDOW_MAXIMIZED) k = 240;
	if (3 * k <= mw) set_size(3 * k, 2 * k);
	else if (cw < mw) set_size(mw, mh);
	else set_size(720, 480);
	save();
}

static void set_full(int full)
{
	if (full) SDL_SetWindowAspectRatio(win, 0, 0);   // the screen has its own shape: the picture gets black sides
	SDL_SetWindowFullscreen(win, full != 0);
	SDL_SyncWindow(win);
	if (!full) SDL_SetWindowAspectRatio(win, bbr_wide_aspect(), bbr_wide_aspect());
	repaint = 1;
}

void win_window_fullscreen(void)
{
	if (win == NULL) return;
	set_full(!is_full());
	save();
}

// 1: the event was for the window, the game does not get it.
int win_window_event(const SDL_Event* e)
{
	static int enter_taken;
	if (win == NULL) return 0;
	switch (e->type)
	{
		case SDL_EVENT_WINDOW_EXPOSED: repaint = 1; return 0;
		case SDL_EVENT_WINDOW_RESIZED: case SDL_EVENT_WINDOW_ENTER_FULLSCREEN: case SDL_EVENT_WINDOW_LEAVE_FULLSCREEN:
			repaint = 1;
			save();
			return 0;
		case SDL_EVENT_KEY_DOWN:
		{
			const SDL_Scancode s = e->key.scancode;
			const int enter = (s == SDL_SCANCODE_RETURN || s == SDL_SCANCODE_KP_ENTER) && (e->key.mod & SDL_KMOD_ALT);
			if (enter || s == SDL_SCANCODE_F11)
			{
				if (enter) enter_taken = 1;
				if (!e->key.repeat) win_window_fullscreen();
				return 1;
			}
			if (s != SDL_SCANCODE_F9) return 0;
			if (!e->key.repeat) win_window_step();
			return 1;
		}
		case SDL_EVENT_KEY_UP:
		{
			const SDL_Scancode s = e->key.scancode;
			if (s == SDL_SCANCODE_F11 || s == SDL_SCANCODE_F9) return 1;
			if (enter_taken && (s == SDL_SCANCODE_RETURN || s == SDL_SCANCODE_KP_ENTER)) { enter_taken = 0; return 1; }
			return 0;
		}
	}
	return 0;
}

// The graphics turned out to be OpenGL: what win_window_init does for it when it is asked for by name, before the first picture.
void win_window_gl(void)
{
	RECT r;
	if (child == NULL || !layout(&r)) return;
	view = r;
	place();
	first = 1;
	win_window_paint();
}

// Sets the window up as it was last left. Returns the window the game is to be drawn into.
void* win_window_init(SDL_Window* w)
{
	win = w;
	parent = SDL_GetPointerProperty(SDL_GetWindowProperties(w), SDL_PROP_WINDOW_WIN32_HWND_POINTER, NULL);
	if (parent == NULL) return NULL;
	WNDCLASSW c = {0};
	c.lpfnWndProc = DefWindowProcW;
	c.hInstance = GetModuleHandleW(NULL);
	c.lpszClassName = L"BBR_picture";
	RegisterClassW(&c);
	SetWindowLongPtrW(parent, GWL_STYLE, GetWindowLongPtrW(parent, GWL_STYLE) | WS_CLIPCHILDREN);
	// disabled: the mouse goes through it to the game's window
	child = CreateWindowExW(0, c.lpszClassName, NULL, WS_CHILD | WS_VISIBLE | WS_DISABLED, 0, 0, 720, 480, parent, NULL, c.hInstance, NULL);
	SDL_SetWindowResizable(w, true);
	SDL_SetWindowMinimumSize(w, bbr_wide_on() ? bbr_wide_width(320) : 480, 320);
	SDL_SetWindowAspectRatio(w, bbr_wide_aspect(), bbr_wide_aspect());

	int ww = 720, wh = 480, full = 0;
	keep = !(getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP"));
	if (keep)
	{
		DWORD n = GetModuleFileNameW(NULL, ini, 1000);
		if (n >= 1000) n = 0;
		while (n > 0 && ini[n - 1] != L'\\') n--;
		if (n == 0) keep = 0;
		else wcscpy(ini + n, L"window.ini");
		FILE* f = keep ? bbr_open(ini, "r") : NULL;
		if (f != NULL)
		{
			int a = 0, b = 0, m = 0;
			char input[128] = {0};
			size_t len = fread(input, 1, sizeof(input) - 1, f);
			const int got = len < sizeof(input) - 1 && !memchr(input, 0, len)
			    ? sscanf(input, " size=%5dx%5d fullscreen=%1d", &a, &b, &m) : 0;
			if (got >= 2 && a >= 480 && b >= 320 && a <= 16384 && b <= 16384) { ww = a; wh = b; }
			if (got == 3 && m == 1) full = 1;
			fclose(f);
		}
		kept_w = ww; kept_h = wh; kept_full = full;
	}
	else
	{
		const char* e = getenv("BBR_WINDOW");
		if (e != NULL && !strcmp(e, "full")) full = 1;
		else if (e != NULL && (sscanf(e, "%5dx%5d", &ww, &wh) != 2 || ww < 480 || wh < 320 || ww > 16384 || wh > 16384)) { ww = 720; wh = 480; }
	}
	if (bbr_wide_on() && (keep || getenv("BBR_WINDOW") == NULL)) ww = bbr_wide_width(wh);
	if (!keep && getenv("BBR_BIGSCREEN") != NULL)
	{
		int n = 0, most = 0;
		SDL_DisplayID to = 0, * all = SDL_GetDisplays(&n);
		SDL_Rect b;
		for (int i = 0; all != NULL && i < n; i++)
			if (SDL_GetDisplayBounds(all[i], &b) && b.w * b.h > most) { most = b.w * b.h; to = all[i]; }
		SDL_free(all);
		if (to != 0) { SDL_SetWindowPosition(win, SDL_WINDOWPOS_CENTERED_DISPLAY(to), SDL_WINDOWPOS_CENTERED_DISPLAY(to)); SDL_SyncWindow(win); }
	}
	if (ww != 720 || wh != 480) set_size(ww, wh);
	if (full) set_full(1);

	// the loading picture is 720x480, in the middle; the first frame fills the window
	RECT r;
	GetClientRect(parent, &r);
	SetRect(&view, (r.right - 720) / 2, (r.bottom - 480) / 2, (r.right - 720) / 2 + 720, (r.bottom - 480) / 2 + 480);
	// OpenGL has no loading picture: at its full size before the driver first sees it, not enlarged under it
	if (use_gl() && layout(&r)) view = r;
	if (child != NULL)
	{
		place();
		win_window_paint();
	}
	return child != NULL ? child : parent;
}
