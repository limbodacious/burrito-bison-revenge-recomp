// settings.ini beside the program: the run-time switches as a file. It is written with the
// defaults on the first start. A switch already set in the environment wins over the file.
// Only the names and values listed here are taken; everything else in the file is ignored.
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
	{ "mute", "0", "BBR_MUTE", NULL }, { "mute", "1", "BBR_MUTE", "1" },
	{ "skip_intro", "0", "BBR_NOINTRO", NULL }, { "skip_intro", "1", "BBR_NOINTRO", "1" },
	{ "loading_bar", "1", "BBR_LOADBAR", NULL }, { "loading_bar", "0", "BBR_LOADBAR", "0" },
	{ "quiet_crowd", "1", "BBR_QUIET_CROWD", NULL }, { "quiet_crowd", "0", "BBR_QUIET_CROWD", "0" },
	{ "original_shop", "0", "BBR_MONEY_BUTTON", NULL }, { "original_shop", "1", "BBR_MONEY_BUTTON", "1" },
};

static const char defaults[] =
	"; Burrito Bison Revenge settings. Change a value, then start the game again.\r\n"
	"; Window size and fullscreen are set in the game (F9, F11) and kept in window.ini.\r\n"
	"\r\n"
	"renderer = auto        ; auto, vulkan, dx12, opengl, software\r\n"
	"smoothing = full       ; full = edges as Flash draws them, plain = lighter on the graphics chip\r\n"
	"fast_smoothing = 1     ; 0 = the older way of drawing full smoothing\r\n"
	"reset_workaround = 1   ; experimental, for graphics driver resets; 0 = off\r\n"
	"vsync = 1\r\n"
	"show_fps = 0           ; 1 = print the frame rate to the log\r\n"
	"mute = 0\r\n"
	"skip_intro = 0\r\n"
	"loading_bar = 1\r\n"
	"quiet_crowd = 1        ; 0 = the crowd at its original volume\r\n"
	"original_shop = 0      ; 1 = the shop without this port's changes\r\n";

static char* word(char* s)   // trimmed, lower case
{
	while (*s == ' ' || *s == '\t') s++;
	char* e = s + strlen(s);
	while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r' || e[-1] == '\n')) *--e = 0;
	for (char* p = s; *p; p++) if (*p >= 'A' && *p <= 'Z') *p += 'a' - 'A';
	return s;
}

__attribute__((constructor)) static void settings_load(void)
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
		return;
	}
	char line[256];
	for (int count = 0; count < 200 && fgets(line, sizeof(line), f) != NULL; count++)
	{
		if (!strchr(line, '\n') && !feof(f)) break;   // never parse a line fragment
		char* rest = strchr(line, ';');
		if (rest != NULL) *rest = 0;
		char* eq = strchr(line, '=');
		if (eq == NULL) continue;
		*eq = 0;
		const char* key = word(line);
		const char* value = word(eq + 1);
		for (size_t i = 0; i < sizeof(choices) / sizeof(choices[0]); i++)
		{
			const Choice* c = &choices[i];
			if (strcmp(key, c->key) != 0 || strcmp(value, c->value) != 0) continue;
			if (c->set != NULL && getenv(c->env) == NULL) _putenv_s(c->env, c->set);
			break;
		}
	}
	fclose(f);
}
