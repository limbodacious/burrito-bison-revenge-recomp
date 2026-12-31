// Controller support for the Windows build. The game knows the mouse, Space and P, so the pad is turned into
// ordinary SDL mouse and key events and goes the same way as the real ones (window scaling included).
//
//   left stick  move the pointer, faster the further it is held    d-pad  nudge the pointer (held: repeats)
//   A           left click (held: drag, as with the mouse)         X, RT  Space: launch, stomp/rocket, retry
//   Start, Back P: pause and resume
//
// Rumble: the game shakes its camera on every big hit, and the pad shakes with it (rumble = 1, BBR_RUMBLE=0 turns
// it off). tools/patch_game.py calls win_pad_shake from ExtendedCam.camShake.
//
// BBR_PADTEST=<file> plugs in a pretend pad and works it from the file, so this can be tried with no pad. A line
// is "<ms after the first frame> <name> <value>", in time order. name: an SDL button (a x start back dpup dpdown
// dpleft dpright) with value 1 or 0, an SDL axis (leftx lefty righttrigger) with -32768..32767, or plug, unplug
// (these two take a value too, which is ignored).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>

#define MAX_PADS 4
#define DEAD_ZONE 0.22f
#define TRIGGER_DOWN 20000   // two levels, so a trigger resting near one does not chatter
#define TRIGGER_UP 12000
#define REPEAT_FIRST_MS 300
#define REPEAT_MS 80

enum { ACT_CLICK, ACT_SPACE, ACT_PAUSE, ACT_COUNT };

static SDL_Gamepad* pads[MAX_PADS];
static SDL_Window* window;
static unsigned held[ACT_COUNT];   // which buttons hold each action down: it is let go when the last one is
static float px, py;               // the pointer, in window coordinates
static int have_pos, on, testing;
static Uint64 last_frame, next_scan, next_repeat;

// --- what goes to the game --------------------------------------------------
static void push_motion(void)
{
	SDL_Event e;
	SDL_zero(e);
	e.type = SDL_EVENT_MOUSE_MOTION;
	e.motion.windowID = SDL_GetWindowID(window);
	e.motion.x = px;
	e.motion.y = py;
	SDL_PushEvent(&e);
}

static void push_click(int down)
{
	SDL_Event e;
	SDL_zero(e);
	e.type = down ? SDL_EVENT_MOUSE_BUTTON_DOWN : SDL_EVENT_MOUSE_BUTTON_UP;
	e.button.windowID = SDL_GetWindowID(window);
	e.button.button = SDL_BUTTON_LEFT;
	e.button.down = down != 0;
	e.button.clicks = 1;
	e.button.x = px;
	e.button.y = py;
	SDL_PushEvent(&e);
}

static void push_key(SDL_Scancode scancode, SDL_Keycode key, Uint16 raw, int down)
{
	SDL_Event e;
	SDL_zero(e);
	e.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
	e.key.windowID = SDL_GetWindowID(window);
	e.key.scancode = scancode;
	e.key.key = key;
	e.key.raw = raw;   // the Windows scan code: win_platform.c finds the Flash key code from it
	e.key.down = down != 0;
	SDL_PushEvent(&e);
}

// the pointer starts where the mouse is, or in the middle if the mouse was never there
static void find_pointer(void)
{
	if (have_pos) return;
	int w = 0, h = 0;
	SDL_GetWindowSize(window, &w, &h);
	px = (float) w / 2;
	py = (float) h / 2;
	have_pos = 1;
}

static void act(int action, unsigned source, int down)
{
	const unsigned was = held[action];
	held[action] = down ? was | source : was & ~source;
	if (window == NULL || !was == !held[action]) return;
	down = held[action] != 0;
	if (action == ACT_CLICK)
	{
		find_pointer();
		if (down) push_motion();   // so the button under the pointer knows it is there
		push_click(down);
	}
	else if (action == ACT_SPACE) push_key(SDL_SCANCODE_SPACE, SDLK_SPACE, 0x39, down);
	else push_key(SDL_SCANCODE_P, SDLK_P, 0x19, down);
}

static void release_all(void)
{
	for (int a = 0; a < ACT_COUNT; a++) act(a, ~0u, 0);
}

static void move_pointer(float dx, float dy)
{
	if (window == NULL || (dx == 0 && dy == 0)) return;
	find_pointer();
	int w = 0, h = 0;
	SDL_GetWindowSize(window, &w, &h);
	px = SDL_clamp(px + dx, 0.0f, (float) (w > 0 ? w - 1 : 0));
	py = SDL_clamp(py + dy, 0.0f, (float) (h > 0 ? h - 1 : 0));
	push_motion();
	// the visible pointer is the system's own, moved along; a test leaves the real mouse alone
	if (!testing && (SDL_GetWindowFlags(window) & SDL_WINDOW_INPUT_FOCUS)) SDL_WarpMouseInWindow(window, px, py);
}

static float nudge_size(void)
{
	int w = 0;
	if (window != NULL) SDL_GetWindowSize(window, &w, NULL);
	return (float) w / 36.0f;   // 20 pixels of the 720 wide picture
}

// --- pads coming and going --------------------------------------------------
static void open_pads(void)
{
	int n = 0;
	SDL_JoystickID* ids = SDL_GetGamepads(&n);
	if (ids == NULL) return;
	for (int i = 0; i < n; i++)
	{
		if (SDL_GetGamepadFromID(ids[i]) != NULL) continue;   // open already
		int slot = 0;
		while (slot < MAX_PADS && pads[slot] != NULL) slot++;
		if (slot == MAX_PADS) break;
		pads[slot] = SDL_OpenGamepad(ids[i]);
		if (pads[slot] != NULL) fprintf(stderr, "[pad] connected: %s\n", SDL_GetGamepadName(pads[slot]));
		else fprintf(stderr, "[pad] cannot open: %s\n", SDL_GetError());
	}
	SDL_free(ids);
}

static void close_pad(SDL_JoystickID id)
{
	for (int i = 0; i < MAX_PADS; i++)
	{
		if (pads[i] == NULL || SDL_GetGamepadID(pads[i]) != id) continue;
		SDL_CloseGamepad(pads[i]);
		pads[i] = NULL;
		release_all();   // or what it held stays held
		fprintf(stderr, "[pad] disconnected\n");
	}
}

// --- the pretend pad (BBR_PADTEST) ------------------------------------------
static FILE* test_file;
static SDL_JoystickID test_id;
static SDL_Joystick* test_stick;

static bool SDLCALL test_rumble(void* user, Uint16 low, Uint16 high)
{
	(void) user;
	fprintf(stderr, "[pad] rumble %u %u\n", low, high);
	return true;
}

static void test_plug(void)
{
	if (test_id != 0) return;
	SDL_VirtualJoystickDesc d;
	SDL_INIT_INTERFACE(&d);
	d.type = SDL_JOYSTICK_TYPE_GAMEPAD;
	d.naxes = SDL_GAMEPAD_AXIS_COUNT;
	d.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
	d.name = "Pretend pad";
	d.Rumble = test_rumble;
	test_id = SDL_AttachVirtualJoystick(&d);
	test_stick = test_id != 0 ? SDL_OpenJoystick(test_id) : NULL;
	if (test_stick == NULL) { fprintf(stderr, "[pad] ERROR pretend pad: %s\n", SDL_GetError()); return; }
	// a pretend trigger starts half way down unless told otherwise
	SDL_SetJoystickVirtualAxis(test_stick, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_JOYSTICK_AXIS_MIN);
	SDL_SetJoystickVirtualAxis(test_stick, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, SDL_JOYSTICK_AXIS_MIN);
}

static void test_unplug(void)
{
	if (test_id == 0) return;
	if (test_stick != NULL) SDL_CloseJoystick(test_stick);
	SDL_DetachVirtualJoystick(test_id);
	test_stick = NULL;
	test_id = 0;
}

static void test_step(Uint64 now)
{
	static Uint64 start;
	static int at = -1, value;
	static char name[32];
	if (test_file == NULL) return;
	if (start == 0) start = now;
	for (;;)
	{
		if (at < 0 && fscanf(test_file, "%d %31s %d", &at, name, &value) != 3)
		{
			fclose(test_file);
			test_file = NULL;
			fprintf(stderr, "[pad] test end\n");
			return;
		}
		if ((Uint64) at > now - start) return;
		at = -1;
		fprintf(stderr, "[pad] test %s %d, pointer %.0f,%.0f\n", name, value, px, py);
		const SDL_GamepadButton b = SDL_GetGamepadButtonFromString(name);
		const SDL_GamepadAxis a = SDL_GetGamepadAxisFromString(name);
		if (strcmp(name, "plug") == 0) test_plug();
		else if (strcmp(name, "unplug") == 0) test_unplug();
		else if (test_stick != NULL && b != SDL_GAMEPAD_BUTTON_INVALID) SDL_SetJoystickVirtualButton(test_stick, b, value != 0);
		else if (test_stick != NULL && a != SDL_GAMEPAD_AXIS_INVALID) SDL_SetJoystickVirtualAxis(test_stick, a, (Sint16) value);
		else fprintf(stderr, "[pad] ERROR test line: %s\n", name);
	}
}

// --- rumble -----------------------------------------------------------------
static float shake;         // how strong it is now, 0 to 1
static Uint64 shake_end;

// frames: how long, 45 a second. up, side: how far the camera moves, in pixels (3 when fast, 50 for the hardest hit)
void win_pad_shake(double frames, double up, double side)
{
	const char* e = getenv("BBR_RUMBLE");
	if (!on || (e != NULL && e[0] == '0')) return;
	const double far = SDL_max(SDL_fabs(up), SDL_fabs(side));
	if (!(far >= 2) || !(frames > 0)) return;
	const float strength = (float) SDL_min(0.15 + far / 55.0, 1.0);
	const Uint64 now = SDL_GetTicks();
	if (now < shake_end && strength < shake) return;   // a light one does not cut a hard one short
	const Uint32 ms = (Uint32) SDL_clamp(frames * 1000.0 / 45.0, 120.0, 1500.0);
	shake = strength; shake_end = now + ms;
	for (int i = 0; i < MAX_PADS; i++)
		if (pads[i] != NULL) SDL_RumbleGamepad(pads[i], (Uint16) (strength * 65535), (Uint16) (strength * strength * 65535), ms);
}

void win_pad_still(void)
{
	shake_end = 0;
	for (int i = 0; i < MAX_PADS; i++) if (pads[i] != NULL) SDL_RumbleGamepad(pads[i], 0, 0, 0);
}

// --- what win_platform.c calls ----------------------------------------------
void win_pad_init(void)
{
	const char* script = getenv("BBR_PADTEST");
	testing = script != NULL;
	// other test runs must repeat exactly, so a pad lying about stays out of them
	if (!testing && (getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP"))) return;
	if (testing) SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
	if (!SDL_InitSubSystem(SDL_INIT_GAMEPAD)) { fprintf(stderr, "[pad] no controller support: %s\n", SDL_GetError()); return; }
	on = 1;
	if (testing)
	{
		test_file = fopen(script, "r");
		if (test_file == NULL) fprintf(stderr, "[pad] ERROR cannot read %s\n", script);
		test_plug();
	}
}

void win_pad_event(const SDL_Event* e)
{
	if (!on) return;
	switch (e->type)
	{
		case SDL_EVENT_MOUSE_MOTION:
			// the real mouse takes the pointer with it (our own moves come back within a pixel or so)
			if (!have_pos || SDL_fabsf(e->motion.x - px) > 2 || SDL_fabsf(e->motion.y - py) > 2)
			{
				px = e->motion.x;
				py = e->motion.y;
				have_pos = 1;
			}
			break;
		case SDL_EVENT_GAMEPAD_ADDED: open_pads(); break;
		case SDL_EVENT_GAMEPAD_REMOVED: close_pad(e->gdevice.which); break;
		case SDL_EVENT_WINDOW_FOCUS_LOST: memset(held, 0, sizeof(held)); break;   // win_platform.c lets go itself
		case SDL_EVENT_GAMEPAD_BUTTON_DOWN: case SDL_EVENT_GAMEPAD_BUTTON_UP:
		{
			const int down = e->gbutton.down;
			int dx = 0, dy = 0;
			switch (e->gbutton.button)
			{
				case SDL_GAMEPAD_BUTTON_SOUTH: act(ACT_CLICK, 1, down); break;
				case SDL_GAMEPAD_BUTTON_WEST: act(ACT_SPACE, 1, down); break;
				case SDL_GAMEPAD_BUTTON_START: act(ACT_PAUSE, 1, down); break;
				case SDL_GAMEPAD_BUTTON_BACK: act(ACT_PAUSE, 2, down); break;
				case SDL_GAMEPAD_BUTTON_DPAD_LEFT: dx = -1; break;
				case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: dx = 1; break;
				case SDL_GAMEPAD_BUTTON_DPAD_UP: dy = -1; break;
				case SDL_GAMEPAD_BUTTON_DPAD_DOWN: dy = 1; break;
			}
			if (down && (dx || dy))
			{
				next_repeat = SDL_GetTicks() + REPEAT_FIRST_MS;
				move_pointer((float) dx * nudge_size(), (float) dy * nudge_size());
			}
			break;
		}
		case SDL_EVENT_GAMEPAD_AXIS_MOTION:
			if (e->gaxis.axis != SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) break;
			if (e->gaxis.value > TRIGGER_DOWN) act(ACT_SPACE, 2, 1);
			else if (e->gaxis.value < TRIGGER_UP) act(ACT_SPACE, 2, 0);
			break;
	}
}

void win_pad_frame(SDL_Window* w)
{
	if (!on) return;
	window = w;
	const Uint64 now = SDL_GetTicks();
	if (testing) test_step(now);
	if (now >= next_scan)   // the loading screen throws events away, "a pad was added" among them
	{
		open_pads();
		next_scan = now + 1000;
	}
	float dt = last_frame ? (float) (now - last_frame) / 1000.0f : 0;
	if (dt > 0.05f) dt = 0.05f;   // after a stall the pointer does not leap
	last_frame = now;
	if (w == NULL || (!testing && !(SDL_GetWindowFlags(w) & SDL_WINDOW_INPUT_FOCUS))) return;

	float sx = 0, sy = 0, far = 0;   // the stick held furthest, of all pads
	int dx = 0, dy = 0;
	for (int i = 0; i < MAX_PADS; i++)
	{
		if (pads[i] == NULL) continue;
		const float x = (float) SDL_GetGamepadAxis(pads[i], SDL_GAMEPAD_AXIS_LEFTX) / 32767.0f;
		const float y = (float) SDL_GetGamepadAxis(pads[i], SDL_GAMEPAD_AXIS_LEFTY) / 32767.0f;
		const float m = SDL_sqrtf(x * x + y * y);
		if (m > far) { far = m; sx = x; sy = y; }
		dx += SDL_GetGamepadButton(pads[i], SDL_GAMEPAD_BUTTON_DPAD_RIGHT) - SDL_GetGamepadButton(pads[i], SDL_GAMEPAD_BUTTON_DPAD_LEFT);
		dy += SDL_GetGamepadButton(pads[i], SDL_GAMEPAD_BUTTON_DPAD_DOWN) - SDL_GetGamepadButton(pads[i], SDL_GAMEPAD_BUTTON_DPAD_UP);
	}
	if (far > DEAD_ZONE)
	{
		float m = (far - DEAD_ZONE) / (1.0f - DEAD_ZONE);
		if (m > 1) m = 1;
		int width = 0;
		SDL_GetWindowSize(w, &width, NULL);
		// slow and exact near the middle, the whole width in about a second at the edge
		const float speed = (float) width * (0.12f * m + 0.83f * m * m * m);
		move_pointer(sx / far * speed * dt, sy / far * speed * dt);
	}
	if ((dx || dy) && now >= next_repeat)
	{
		next_repeat = now + REPEAT_MS;
		move_pointer((float) SDL_clamp(dx, -1, 1) * nudge_size(), (float) SDL_clamp(dy, -1, 1) * nudge_size());
	}
}
