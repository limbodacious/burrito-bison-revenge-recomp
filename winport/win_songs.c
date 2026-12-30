// Which song a flight plays. BBR_SONG1 to BBR_SONG4 = percent for music1, music3, music4 and music32 (settings.ini:
// song_1 to song_4). None set: the game chooses, as in Flash (1 and 2 take turns; it never reaches 3 or 4).
// Some set: an unset 1 or 2 shares what is left of 100, an unset 3 or 4 is never played. The sum need not be 100.
#include <windows.h>
#include <stdlib.h>
#include <stdint.h>

// -1: the game chooses; 0 to 3: that song. tools/patch_game.py calls it once a throw.
int bbr_song_pick(void)
{
	static const char* const names[4] = { "BBR_SONG1", "BBR_SONG2", "BBR_SONG3", "BBR_SONG4" };
	static int ready, part[4], sum;
	if (!ready)
	{
		ready = 1;
		int open = 0, set = 0, any = 0;
		for (int i = 0; i < 4; i++)
		{
			const char* e = getenv(names[i]);
			part[i] = e != NULL && *e != 0 ? atoi(e) : -1;
			if (part[i] > 100) part[i] = 100;
			if (part[i] >= 0) { set += part[i]; any = 1; }
			else if (i < 2) open++;
		}
		const int left = set < 100 ? 100 - set : 0;
		for (int i = 0; i < 4; i++)
		{
			if (part[i] < 0) part[i] = i < 2 ? left / open : 0;
			sum += part[i];
		}
		if (!any) sum = 0;
	}
	if (sum <= 0) return -1;
	LARGE_INTEGER t;
	QueryPerformanceCounter(&t);
	uint64_t x = (uint64_t) t.QuadPart + 0x9E3779B97F4A7C15ull;
	x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
	x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
	x ^= x >> 31;
	int at = (int) (x % (uint64_t) sum);
	for (int i = 0; i < 3; i++) { if (at < part[i]) return i; at -= part[i]; }
	return 3;
}
