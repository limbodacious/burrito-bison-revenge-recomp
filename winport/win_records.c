// records.txt beside the program: the best time to each giant door, the best clear time and lifetime totals. The
// game keeps none of these (it sent some to Kongregate and forgot them). The file is also where they are read back
// from, so deleting it starts them over. The game's own save is not touched.
//
// Also "is a flight going on", for pausing when the window is left (win_platform.c).
//
// tools/patch_game.py puts the calls into the game: bbr_flight_start at the throw, bbr_flight_end when it failed or
// the last door was passed, bbr_record_door as each giant door of the story goes.
// BBR_RECORDS=<file> writes there instead (tests; other test runs write nothing). Not kept with unlock_all.
#include <windows.h>
#include "win_files.h"
#include <math.h>
#include <stdlib.h>

extern double bbr_game_number(const char* name);   // a number of GameplayMain: winport/state.inc

#define DOORS 4
static const char* const door_names[DOORS] = { "Ravaged Arena", "Sweet Desert", "Gummy Forest", "Whipped Mountains" };
static double best[DOORS];   // tenths of a second; 0 = not yet
static double flights, gummies, lucky, doors, fires, farthest;
static struct { const char* name; double* value; } const totals[] = {
	{ "Flights", &flights }, { "Gummies squashed", &gummies }, { "Lucky gummies squashed", &lucky },
	{ "Doors broken", &doors }, { "Flights with pants on fire", &fires }, { "Longest survival flight in metres", &farthest },
};
#define TOTALS (sizeof(totals) / sizeof(totals[0]))
static double counted[4];     // of this flight, already in the totals
static unsigned passed;       // giant doors of this flight
static int flying, survival;
static wchar_t path[1024];

int bbr_in_flight(void) { return flying; }

static int ready(void)
{
	static int state = -1;
	if (state >= 0) return state;
	state = 0;
	const char* unlocked = getenv("BBR_UNLOCK");
	const char* where = getenv("BBR_RECORDS");
	if (where != NULL) { if (!MultiByteToWideChar(CP_ACP, 0, where, -1, path, 1000)) return 0; }
	else
	{
		if (getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP") || (unlocked != NULL && unlocked[0] == '1')) return 0;
		const DWORD n = GetModuleFileNameW(NULL, path, 1000);
		wchar_t* slash = n > 0 && n < 1000 ? wcsrchr(path, L'\\') : NULL;
		if (slash == NULL) return 0;
		wcscpy(slash + 1, L"records.txt");
	}
	state = 1;
	FILE* f = bbr_open(path, "rb");
	if (f == NULL)
	{
		state = GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES;   // there, but not readable: leave it alone
		return state;
	}
	char line[200];
	for (int count = 0; count < 200 && fgets(line, sizeof(line), f) != NULL; count++)
	{
		char* colon = strchr(line, ':');
		if (colon == NULL) continue;
		*colon = 0;
		const char* name = line + strspn(line, " \t");
		for (int i = 0; i < DOORS; i++)
		{
			unsigned m = 0; double s = 0;
			if (strcmp(name, door_names[i]) == 0 && sscanf(colon + 1, "%u:%lf", &m, &s) == 2 && m < 6000 && s >= 0 && s < 60)
				best[i] = m * 600.0 + s * 10.0;
		}
		for (size_t i = 0; i < TOTALS; i++)
		{
			const double v = strcmp(name, totals[i].name) == 0 ? strtod(colon + 1, NULL) : 0;
			if (v > 0 && v < 1e12) *totals[i].value = floor(v);
		}
	}
	fclose(f);
	return 1;
}

static void put_time(FILE* f, const char* name, double tenths)
{
	const long t = lround(tenths);
	if (t > 0) fprintf(f, "  %s: %ld:%02ld.%ld\r\n", name, t / 600, t % 600 / 10, t % 10);
	else fprintf(f, "  %s: not yet\r\n", name);
}

static void save(void)
{
	wchar_t next[1040];
	wcscpy(next, path); wcscat(next, L".tmp");
	FILE* f = bbr_open(next, "wb");
	if (f == NULL) return;
	fputs("BURRITO BISON REVENGE - RECORDS\r\n\r\n"
	      "The game writes this file by itself after every flight.\r\n"
	      "It counts from the first time you played this version. Delete it to start over.\r\n\r\n"
	      "Story mode\r\n", f);
	put_time(f, "Best clear time", best[DOORS - 1]);
	fputs("\r\nFastest time to break each giant door (minutes:seconds)\r\n", f);
	for (int i = 0; i < DOORS; i++) put_time(f, door_names[i], best[i]);
	fputs("\r\nTotals\r\n", f);
	for (size_t i = 0; i < TOTALS; i++) fprintf(f, "  %s: %.0f\r\n", totals[i].name, *totals[i].value);
	const int bad = ferror(f);
	if (fclose(f) != 0 || bad) { DeleteFileW(next); return; }
	MoveFileExW(next, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
}

void bbr_flight_start(void)
{
	flying = 1; passed = 0;
	if (ready()) flights++;
}

void bbr_flight_over(void) { flying = 0; survival = bbr_game_number("unlimited") != 0; }   // failed(); the counts come with bbr_flight_end

// reset: the game sets its own counts back to 0 right after (sendKongStats)
void bbr_flight_end(int reset)
{
	flying = 0;
	if (!ready()) return;
	static const char* const names[4] = { "kongbb2_totalGummySquashed", "kongbb2_totalLuckyGummySquashed", "kongbb2_totalDoorBroken", "kongbb2_pantsOnFire" };
	double* const into[4] = { &gummies, &lucky, &doors, &fires };
	for (int i = 0; i < 4; i++)
	{
		const double v = bbr_game_number(names[i]);
		if (v > counted[i]) *into[i] += v - counted[i];
		counted[i] = reset ? 0 : v > 0 ? v : 0;
	}
	if (survival)
	{
		const double metres = floor(bbr_game_number("kongbb2_survivalBestDistance"));
		if (metres > farthest) farthest = metres;
	}
	survival = 0;
	save();
}

void bbr_record_door(int door)   // 0 to 3; the game may say it twice for one door
{
	if (door < 0 || door >= DOORS || (passed & (1u << door)) || !ready()) return;
	passed |= 1u << door;
	const double t = bbr_game_number("elapsedTime");
	fprintf(stderr, "[records] door %d after %.1f s\n", door + 1, t / 10.0);
	if (!(t >= 1) || (best[door] > 0 && t >= best[door])) return;
	best[door] = t;
	save();
}
