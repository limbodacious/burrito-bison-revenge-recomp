// settings.ini beside the program: the run-time switches as a file. It is written with the
// defaults on the first start. A switch already set in the environment wins over the file.
// Only the names and values listed here are taken; everything else in the file is ignored.
// BBR_MONEY_BUTTON set in the environment also wins over the file's single shop rows.
#include <windows.h>
#include "win_files.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { const char* key; const char* value; const char* env; const char* set; } Choice;
// "set" is what the switch gets; NULL = leave it unset (the default)
static const Choice choices[] = {
	{ "renderer", "auto", "BBR_GPU", NULL }, { "renderer", "vulkan", "BBR_GPU", "vulkan" },
	{ "renderer", "dx12", "BBR_GPU", "dx12" }, { "renderer", "opengl", "BBR_GPU", "gl" },
	{ "renderer", "software", "BBR_GPU", "warp" },
	{ "smoothing", "full", "SWF_HIGH_SCAN", NULL }, { "smoothing", "plain", "SWF_HIGH_SCAN", "0" },
	{ "fast_smoothing", "1", "BBR_SCAN", NULL }, { "fast_smoothing", "0", "BBR_SCAN", "old" },
	{ "reset_workaround", "1", "BBR_FREEZE", NULL }, { "reset_workaround", "0", "BBR_FREEZE", "0" },
	{ "vsync", "1", "BBR_VSYNC", NULL }, { "vsync", "0", "BBR_VSYNC", "0" },
	{ "show_fps", "0", "BBR_FPS", NULL }, { "show_fps", "1", "BBR_FPS", "1" },
	{ "debug_console", "0", "BBR_CONSOLE", NULL }, { "debug_console", "1", "BBR_CONSOLE", "1" },
	{ "problem_logs", "0", "BBR_LOGS", NULL }, { "problem_logs", "1", "BBR_LOGS", "1" },
	{ "mute", "0", "BBR_MUTE", NULL }, { "mute", "1", "BBR_MUTE", "1" },
	{ "skip_intro", "0", "BBR_NOINTRO", NULL }, { "skip_intro", "1", "BBR_NOINTRO", "1" },
	{ "loading_bar", "1", "BBR_LOADBAR", NULL }, { "loading_bar", "0", "BBR_LOADBAR", "0" },
	{ "quiet_crowd", "1", "BBR_QUIET_CROWD", NULL }, { "quiet_crowd", "0", "BBR_QUIET_CROWD", "0" },
	{ "original_shop", "0", "BBR_MONEY_BUTTON", NULL }, { "original_shop", "1", "BBR_MONEY_BUTTON", "1" },
	{ "money_buttons", "auto", "BBR_SHOW_MONEY", NULL }, { "money_buttons", "1", "BBR_SHOW_MONEY", "1" }, { "money_buttons", "0", "BBR_SHOW_MONEY", "0" },
	{ "adult_swim_logo", "auto", "BBR_SHOW_ASLOGO", NULL }, { "adult_swim_logo", "1", "BBR_SHOW_ASLOGO", "1" }, { "adult_swim_logo", "0", "BBR_SHOW_ASLOGO", "0" },
	{ "loading_logo", "auto", "BBR_SHOW_LOADLOGO", NULL }, { "loading_logo", "1", "BBR_SHOW_LOADLOGO", "1" }, { "loading_logo", "0", "BBR_SHOW_LOADLOGO", "0" },
	{ "juicy_beast_logo", "auto", "BBR_SHOW_JUICYLOGO", NULL }, { "juicy_beast_logo", "1", "BBR_SHOW_JUICYLOGO", "1" }, { "juicy_beast_logo", "0", "BBR_SHOW_JUICYLOGO", "0" },
	{ "title_links", "auto", "BBR_SHOW_TITLE_LINKS", NULL }, { "title_links", "1", "BBR_SHOW_TITLE_LINKS", "1" }, { "title_links", "0", "BBR_SHOW_TITLE_LINKS", "0" },
	{ "ending_links", "auto", "BBR_SHOW_ENDING_LINKS", NULL }, { "ending_links", "1", "BBR_SHOW_ENDING_LINKS", "1" }, { "ending_links", "0", "BBR_SHOW_ENDING_LINKS", "0" },
	{ "ending_ad", "auto", "BBR_SHOW_ENDING_AD", NULL }, { "ending_ad", "1", "BBR_SHOW_ENDING_AD", "1" }, { "ending_ad", "0", "BBR_SHOW_ENDING_AD", "0" },
	{ "social_rewards", "auto", "BBR_SOCIAL_REWARDS", NULL }, { "social_rewards", "1", "BBR_SOCIAL_REWARDS", "1" }, { "social_rewards", "0", "BBR_SOCIAL_REWARDS", "0" },
	{ "popup_fix", "1", "BBR_POPUPFIX", NULL }, { "popup_fix", "0", "BBR_POPUPFIX", "0" },
	{ "freeze_fix", "0", "BBR_FREEZEFIX", NULL }, { "freeze_fix", "1", "BBR_FREEZEFIX", "1" }, { "freeze_fix", "gl", "BBR_FREEZEFIX", "gl" },
	{ "low_memory", "0", "BBR_LOWMEM", NULL }, { "low_memory", "1", "BBR_LOWMEM", "1" },
	{ "low_graphics", "0", "BBR_LOWGFX", NULL }, { "low_graphics", "1", "BBR_LOWGFX", "1" },
	{ "widescreen", "0", "BBR_WIDE", "0" }, { "widescreen", "1", "BBR_WIDE", "1" },
	{ "sharp_art", "1", "BBR_ART", NULL }, { "sharp_art", "0", "BBR_ART", "0" },
	{ "sharp_background", "1", "BBR_LIVE", NULL }, { "sharp_background", "0", "BBR_LIVE", "0" },
	{ "flight_timer", "auto", "BBR_TIMER", NULL }, { "flight_timer", "1", "BBR_TIMER", "1" }, { "flight_timer", "0", "BBR_TIMER", "0" },
	{ "unlock_all", "0", "BBR_UNLOCK", NULL }, { "unlock_all", "1", "BBR_UNLOCK", "1" },
	{ "pause_when_away", "1", "BBR_PAUSE_AWAY", NULL }, { "pause_when_away", "0", "BBR_PAUSE_AWAY", "0" },
	{ "rumble", "1", "BBR_RUMBLE", NULL }, { "rumble", "0", "BBR_RUMBLE", "0" },
	{ "keep_speed", "1", "BBR_SKIP", NULL }, { "keep_speed", "0", "BBR_SKIP", "0" },
	{ "smooth_drawing", "0", "BBR_SMOOTH", NULL }, { "smooth_drawing", "1", "BBR_SMOOTH", "auto" },
};

static const char defaults[] =
	"; ==================================================================\r\n"
	";  BURRITO BISON REVENGE - SETTINGS\r\n"
	";\r\n"
	";  1. Change the word or number after the = sign.\r\n"
	";  2. Save this file.\r\n"
	";  3. Close the game and open it again.\r\n"
	";\r\n"
	";  Made a mess? Delete this file. The game makes a fresh one.\r\n"
	";  In the game: F11 = fullscreen, F9 = next window size.\r\n"
	"; ==================================================================\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- SCREEN ----------------\r\n"
	"\r\n"
	"; Fill a wide screen. 1 = wide picture, 0 = the original, narrower one.\r\n"
	"widescreen = 1\r\n"
	"\r\n"
	"; Match the screen's refresh, so the picture doesn't tear. 1 = on, 0 = off.\r\n"
	"vsync = 1\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- STARTING THE GAME ----------------\r\n"
	"\r\n"
	"; The loading screen with the filling bar. 1 = show it, 0 = don't.\r\n"
	"loading_bar = 1\r\n"
	"\r\n"
	"; Jump straight to the title screen: no loading screen, no intro. 1 = skip, 0 = watch them.\r\n"
	"skip_intro = 0\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- SOUND ----------------\r\n"
	"\r\n"
	"; Turn off all sound. 1 = silent, 0 = sound on.\r\n"
	"mute = 0\r\n"
	"\r\n"
	"; How loud the music and the sounds are, in percent. 100 = normal, 50 = half as loud, 0 = silent.\r\n"
	"music_volume = 100\r\n"
	"sound_volume = 100\r\n"
	"\r\n"
	"; The cheering crowd is very loud in the original. 1 = half as loud, 0 = original loudness.\r\n"
	"quiet_crowd = 1\r\n"
	"\r\n"
	"; Which song plays during a flight. A bigger number plays more often, 0 = never.\r\n"
	"; Write auto on all four for the original: songs 1 and 2 take turns.\r\n"
	"song_1 = 33\r\n"
	"song_2 = 33\r\n"
	"; Song 3 is hidden in the original game, which never plays it.\r\n"
	"song_3 = 33\r\n"
	"; Song 4 is from the first Burrito Bison game.\r\n"
	"song_4 = 0\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- PLAYING ----------------\r\n"
	"\r\n"
	"; How fast the game runs, in percent. 100 = normal, 50 = half speed (the slowest).\r\n"
	"game_speed = 100\r\n"
	"\r\n"
	"; Pause by itself when you switch to another window. 1 = on, 0 = off.\r\n"
	"pause_when_away = 1\r\n"
	"\r\n"
	"; Shake the controller on big hits. 1 = on, 0 = off.\r\n"
	"rumble = 1\r\n"
	"\r\n"
	"; The clock that shows how long your flight has lasted.\r\n"
	"; auto = shows up after you beat the game, 1 = always, 0 = never.\r\n"
	"flight_timer = auto\r\n"
	"\r\n"
	"; Try the game with everything unlocked. Your own progress is kept safe and comes back with 0.\r\n"
	"; 1 = on, 0 = off. Needs a folder named save-unlocked next to the game.\r\n"
	"unlock_all = 0\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- ADS AND LINKS ----------------\r\n"
	"; The original has ads and website buttons. Most are hidden here.\r\n"
	"; 1 = show, 0 = hide, auto = do what original_shop says.\r\n"
	"\r\n"
	"; Bring back everything in this section at once. 1 = like the original, 0 = hidden.\r\n"
	"original_shop = 0\r\n"
	"\r\n"
	"; The [adult swim] games logo on the loading screen.\r\n"
	"loading_logo = auto\r\n"
	"\r\n"
	"; The JUICY BEAST logo on the loading screen.\r\n"
	"juicy_beast_logo = auto\r\n"
	"\r\n"
	"; The [adult swim] games button in the shop.\r\n"
	"adult_swim_logo = auto\r\n"
	"\r\n"
	"; The GET MORE MONEY! buttons.\r\n"
	"money_buttons = auto\r\n"
	"\r\n"
	"; The website and MORE GAMES buttons on the title screen.\r\n"
	"title_links = auto\r\n"
	"\r\n"
	"; The share and MORE GAMES buttons on the ending screen.\r\n"
	"ending_links = auto\r\n"
	"\r\n"
	"; The advert box on the ending screen.\r\n"
	"ending_ad = auto\r\n"
	"\r\n"
	"; The share buttons that give you money. 1 = turn grey after you use them, 0 = stay in colour.\r\n"
	"social_rewards = auto\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- HOW SHARP IT LOOKS ----------------\r\n"
	"\r\n"
	"; Smooth edges on the drawings. full = best looking, plain = easier on a slow PC.\r\n"
	"smoothing = full\r\n"
	"\r\n"
	"; Cleaner coins, bills, bears and splats. 1 = cleaner, 0 = original.\r\n"
	"sharp_art = 1\r\n"
	"\r\n"
	"; Sharp walls, stands and ground. 1 = sharp, 0 = softer and easier on a slow PC.\r\n"
	"sharp_background = 1\r\n"
	"\r\n"
	"; Keeps popup text and arrows from jumping around. 1 = fixed, 0 = original.\r\n"
	"popup_fix = 1\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- IF THE GAME IS SLOW OR FREEZES ----------------\r\n"
	"; Change one at a time, from the top.\r\n"
	"\r\n"
	"; When your PC can't keep up: 1 = skip a picture and keep the speed, 0 = slow the game down.\r\n"
	"keep_speed = 1\r\n"
	"\r\n"
	"; Simple graphics: rough edges, no glow or shadows, much less work for the PC. 1 = on, 0 = off.\r\n"
	"low_graphics = 0\r\n"
	"\r\n"
	"; Use less memory. 1 = on, 0 = off.\r\n"
	"low_memory = 0\r\n"
	"\r\n"
	"; How the game talks to your graphics card. auto picks for you.\r\n"
	"; If the picture is broken, try: opengl, vulkan, dx12, software (very slow).\r\n"
	"renderer = auto\r\n"
	"\r\n"
	"; Two tries at stopping freezes. 0 = off, 1 = first try, gl = second try.\r\n"
	"freeze_fix = 0\r\n"
	"\r\n"
	"; Helps when the graphics card stops for a moment. 1 = on, 0 = off.\r\n"
	"reset_workaround = 1\r\n"
	"\r\n"
	"; A quicker way to draw smooth edges. 1 = on, 0 = the older, slower way.\r\n"
	"fast_smoothing = 1\r\n"
	"\r\n"
	"; Extra in-between pictures for smoother movement. Not tested much. 1 = on, 0 = off.\r\n"
	"smooth_drawing = 0\r\n"
	"\r\n"
	"\r\n"
	"; ---------------- FOR FIXING BUGS ----------------\r\n"
	"; You can ignore these.\r\n"
	"\r\n"
	"; Write the frame rate in the debug text. 1 = on, 0 = off.\r\n"
	"show_fps = 0\r\n"
	"\r\n"
	"; Open a second window with the debug text. 1 = on, 0 = off.\r\n"
	"debug_console = 0\r\n"
	"\r\n"
	"; Write crashes and slow moments to text files next to the game. 1 = on, 0 = off.\r\n"
	"problem_logs = 0\r\n";

// crash-report.txt, slow-moments.log, graphics-resets.log and running.txt: only when asked for, and in test runs.
int win_logs(void)
{
	const char* e = getenv("BBR_LOGS");
	if (e != NULL) return e[0] == '1';
	return getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP") || getenv("BBR_DRED");
}

static char* word(char* s)   // trimmed, lower case
{
	while (*s == ' ' || *s == '\t') s++;
	char* e = s + strlen(s);
	while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r' || e[-1] == '\n')) *--e = 0;
	for (char* p = s; *p; p++) if (*p >= 'A' && *p <= 'Z') *p += 'a' - 'A';
	return s;
}

// Widescreen is on when the file does not say (the first start, or a file without the row). win_wide.c takes an
// unset switch as off, and test runs count on that.
static void wide_default(void)
{
	if (getenv("BBR_WIDE") || getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP")) return;
	_putenv_s("BBR_WIDE", "1");
}

// Before every start-up reader of these switches (win_hidebox.c): those have no number, so they run after 102.
__attribute__((constructor(102))) static void settings_load(void)
{
	static wchar_t path[1024];
	const DWORD n = GetModuleFileNameW(NULL, path, 1000);
	if (n == 0 || n >= 1000) return;
	wchar_t* slash = wcsrchr(path, L'\\');
	if (slash == NULL) return;
	wcscpy(slash + 1, L"settings.ini");
	FILE* f = bbr_open(path, "rb");
	if (f == NULL)
	{
		if (getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP")) return;   // test runs leave nothing behind
		if ((f = bbr_open(path, "wbx")) != NULL) { fputs(defaults, f); fclose(f); }
		wide_default();
		return;
	}
	const int all = getenv("BBR_MONEY_BUTTON") != NULL;   // set outside the file
	char line[256];
	for (int count = 0; count < 1000 && fgets(line, sizeof(line), f) != NULL; count++)
	{
		char* text = line;
		if (count == 0 && strncmp(text, "\xEF\xBB\xBF", 3) == 0) text += 3;   // Notepad's UTF-8 mark
		if (!strchr(line, '\n') && !feof(f))   // too long: drop the rest; take it only if a comment had begun
		{
			for (int c; (c = fgetc(f)) != EOF && c != '\n';) { }
			if (!strchr(line, ';')) continue;
		}
		char* rest = strchr(text, ';');
		if (rest != NULL) *rest = 0;
		char* eq = strchr(text, '=');
		if (eq == NULL) continue;
		*eq = 0;
		const char* key = word(text);
		const char* value = word(eq + 1);
		if (strncmp(key, "song_", 5) == 0 && key[5] >= '1' && key[5] <= '4' && key[6] == 0)   // a percent, or auto
		{
			char env[] = "BBR_SONG1", number[4] = "";
			env[8] = key[5];
			const size_t n = strspn(value, "0123456789");
			if (n > 0 && n < 4 && (value[n] == 0 || (value[n] == '%' && value[n + 1] == 0)) && getenv(env) == NULL)
			{
				memcpy(number, value, n);
				_putenv_s(env, number);
			}
			continue;
		}
		const int music = strcmp(key, "music_volume") == 0;
		if (music || strcmp(key, "sound_volume") == 0)   // a percent, for the mixer (tools/patch_sound.py)
		{
			const char* env = music ? "BBR_MUSIC_VOL" : "BBR_SOUND_VOL";
			const int percent = atoi(value);
			char number[12];
			snprintf(number, sizeof(number), "%d", percent);
			if (*value >= '0' && *value <= '9' && percent <= 100 && getenv(env) == NULL) _putenv_s(env, number);
			continue;
		}
		if (strcmp(key, "game_speed") == 0)   // a percent
		{
			const int percent = atoi(value);
			char number[12];
			snprintf(number, sizeof(number), "%d", percent);
			if (percent >= 50 && percent <= 100 && getenv("BBR_SPEED") == NULL) _putenv_s("BBR_SPEED", number);
			continue;
		}
		for (size_t i = 0; i < sizeof(choices) / sizeof(choices[0]); i++)
		{
			const Choice* c = &choices[i];
			if (strcmp(key, c->key) != 0 || strcmp(value, c->value) != 0) continue;
			const int single = strncmp(c->env, "BBR_SHOW_", 9) == 0 || strcmp(c->env, "BBR_SOCIAL_REWARDS") == 0;
			if (c->set != NULL && getenv(c->env) == NULL && !(all && single)) _putenv_s(c->env, c->set);
			break;
		}
	}
	fclose(f);
	wide_default();
	const char* unlock = getenv("BBR_UNLOCK");   // the save made by tools/save_win.py unlock, if it is there; the own one stays as it is
	if (unlock != NULL && unlock[0] == '1' && getenv("SWF_SO_STORE_DIR") == NULL)
	{
		wcscpy(slash + 1, L"save-unlocked");
		const DWORD is = GetFileAttributesW(path);
		if (is != INVALID_FILE_ATTRIBUTES && (is & FILE_ATTRIBUTE_DIRECTORY)) _putenv_s("SWF_SO_STORE_DIR", "save-unlocked");
	}
	if (getenv("BBR_GPU") == NULL)   // the graphics froze here before (win_recover.c)
	{
		wcscpy(slash + 1, L"opengl-after-freeze.txt");
		if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES) _putenv_s("BBR_GPU", "gl");
	}
	const char* low = getenv("BBR_LOWGFX");
	if (low != NULL && low[0] == '1')   // tools/patch_lowgfx.py says what each does
	{
		static const char* const set[][2] = { { "SWF_HIGH_SCAN", "0" }, { "BBR_NOGLOW", "1" }, { "BBR_WAIT", "1" },
			{ "BBR_SPREAD_VERTS", "20000" }, { "BBR_SPREAD_WAIT", "1" } };
		for (size_t i = 0; i < sizeof(set) / sizeof(set[0]); i++)
			if (getenv(set[i][0]) == NULL) _putenv_s(set[i][0], set[i][1]);
	}
}

// The program is linked as a window program, so Windows opens no console for it. debug_console = 1 opens one.
// Output that already goes somewhere (a test's log file, a pipe) keeps going there.
static int goes_somewhere(DWORD which)
{
	const HANDLE h = GetStdHandle(which);
	return h != NULL && h != INVALID_HANDLE_VALUE && GetFileType(h) != FILE_TYPE_UNKNOWN;
}
__attribute__((constructor(103))) static void console_open(void)   // after settings_load
{
	_set_error_mode(_OUT_TO_STDERR);   // a window program would show a box on abort, and wait for a click
	const char* e = getenv("BBR_CONSOLE");
	if (e == NULL || e[0] != '1') return;
	const int out = goes_somewhere(STD_OUTPUT_HANDLE), err = goes_somewhere(STD_ERROR_HANDLE);
	if ((out && err) || !AllocConsole()) return;
	SetConsoleTitleW(L"Burrito Bison Revenge: debug text");
	if (!out) freopen("CONOUT$", "w", stdout);
	if (!err) freopen("CONOUT$", "w", stderr);
	// a click in the console would select text, and the game would stop at its next line until a key is pressed
	DWORD mode = 0;
	const HANDLE in = CreateFileW(L"CONIN$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
	if (in != INVALID_HANDLE_VALUE)
	{
		if (GetConsoleMode(in, &mode)) SetConsoleMode(in, (mode & ~(DWORD) ENABLE_QUICK_EDIT_MODE) | ENABLE_EXTENDED_FLAGS);
		CloseHandle(in);
	}
}
