// Fills the game's big tables, intro and sounds at start from the files in game-data beside the program.
// The program holds none of them. If one is missing or from another version, FirstStart.exe (winport/convert) makes them.
// tools/game_data.py writes the files and game_data.h; check: tools/check_game_data.py
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "win_files.h"
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include "game_data.h"

#define PLACE(name, file, size, columns, adler) extern unsigned char name[];
GAME_TABLES(PLACE)
#define ROW(name, file, size, columns, adler) { name, file, size, columns, adler },
static const struct { unsigned char* to; const wchar_t* file; unsigned size, columns, adler; } game_tables[] = { GAME_TABLES(ROW) };
extern unsigned char bbr_jb_raw[], bbr_jb_image[], bbr_snd_raw[], bbr_snd_image[];

static int alone(void) { return getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP"); }   // a test: nobody to press OK

static _Noreturn void stop(const wchar_t* file, const wchar_t* why)
{
	wchar_t text[600];
	_snwprintf(text, 600, L"%ls %ls.\n\nIt belongs in the game-data folder next to the program. Without it the game cannot start.\n\n"
	                      L"Delete the game-data folder and open the game again to make it new.", file, why);
	text[599] = 0;
	fprintf(stderr, "[game-data] %ls %ls\n", file, why); fflush(stderr);
	if (!alone())
		MessageBoxW(NULL, text, L"Burrito Bison Revenge", MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
	ExitProcess(3);
}

// Is each file there, and does it end in this version's checksum? read_table looks at the rest.
static int files_ready(const wchar_t* folder)
{
	wchar_t path[1200];
	for (int i = 0; i < (int) (sizeof(game_tables) / sizeof(game_tables[0])); i++)
	{
		_snwprintf(path, 1200, L"%lsgame-data\\%ls", folder, game_tables[i].file);
		FILE* f = bbr_open(path, "rb");
		unsigned char end[4];
		const int good = f && _fseeki64(f, -4, SEEK_END) == 0 && fread(end, 1, 4, f) == 4
		                 && ((unsigned) end[0] << 24 | end[1] << 16 | end[2] << 8 | end[3]) == game_tables[i].adler;
		if (f) fclose(f);
		if (!good) return 0;
	}
	_snwprintf(path, 1200, L"%lsgame-data\\bbr_k.swf", folder);
	return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES;
}

static void make_files(void)
{
	wchar_t folder[1000], exe[1100], line[1200];
	const DWORD n = GetModuleFileNameW(NULL, folder, 1000);
	wchar_t* name = n > 0 && n < 1000 ? wcsrchr(folder, L'\\') : NULL;
	if (name == NULL) return;   // read_all says so
	name[1] = 0;
	if (files_ready(folder)) return;
	_snwprintf(exe, 1100, L"%lsFirstStart.exe", folder);
	_snwprintf(line, 1200, L"\"%ls\"%ls", exe, alone() ? L" --quiet" : L"");
	STARTUPINFOW s = { .cb = sizeof s };
	PROCESS_INFORMATION p;
	if (!CreateProcessW(exe, line, NULL, NULL, FALSE, 0, NULL, folder, &s, &p)) return;   // read_all names the missing file
	CloseHandle(p.hThread);
	WaitForSingleObject(p.hProcess, INFINITE);
	DWORD code = 2;
	GetExitCodeProcess(p.hProcess, &code);
	CloseHandle(p.hProcess);
	if (code == 1 || code == 2) ExitProcess(3);   // stopped by the player, or it said what was wrong
	if (code) stop(L"The game's art", L"could not be made, FirstStart.exe stopped early");
}

static unsigned char* read_all(const wchar_t* file, size_t most, size_t* size)
{
	wchar_t path[1200];
	const DWORD n = GetModuleFileNameW(NULL, path, 1000);
	wchar_t* name = n > 0 && n < 1000 ? wcsrchr(path, L'\\') : NULL;
	if (name == NULL) stop(file, L"cannot be found, because the path to the program is too long");
	_snwprintf(name + 1, 190, L"game-data\\%ls", file);
	FILE* f = bbr_open(path, "rb");
	if (f == NULL) stop(file, L"is missing or cannot be opened");
	const long long length = _filelengthi64(_fileno(f));
	if (length <= 8 || (unsigned long long) length > most) stop(file, L"is damaged or from another version");
	unsigned char* data = malloc((size_t) length);
	if (data == NULL) stop(file, L"does not fit in this computer's free memory");
	if (fread(data, 1, (size_t) length, f) != (size_t) length) stop(file, L"cannot be read");
	fclose(f);
	*size = (size_t) length;
	return data;
}

static void read_table(int i)
{
	const unsigned size = game_tables[i].size, columns = game_tables[i].columns;
	size_t length;
	unsigned char* packed = read_all(game_tables[i].file, size, &length);
	unsigned char* all = columns == 1 ? game_tables[i].to : malloc(size);
	if (all == NULL) stop(game_tables[i].file, L"does not fit in this computer's free memory");
	// zlib compares the data with the checksum at the file's end; that checksum must be this version's
	const unsigned char* end = packed + length - 4;
	const unsigned adler = (unsigned) end[0] << 24 | end[1] << 16 | end[2] << 8 | end[3];
	uLongf got = size;
	if (adler != game_tables[i].adler || uncompress(all, &got, packed, (uLong) length) != Z_OK || got != size)
		stop(game_tables[i].file, L"is damaged or from another version");
	free(packed);
	if (columns == 1) return;
	const unsigned char* p = all;
	for (unsigned c = 0; c < columns; c++) for (size_t j = c; j < size; j += columns) game_tables[i].to[j] = *p++;
	free(all);
}

// The first `size` bytes of a compressed SWF's uncompressed form.
static int open_swf(unsigned char* to, unsigned size, const unsigned char* swf, unsigned length)
{
	memcpy(to, swf, 8); to[0] = 'F';
	z_stream z = {0};
	z.next_in = (Bytef*) swf + 8; z.avail_in = length - 8;
	z.next_out = to + 8; z.avail_out = size - 8;
	if (inflateInit(&z) != Z_OK) return 0;
	const int r = inflate(&z, Z_SYNC_FLUSH);
	const int whole = (r == Z_OK || r == Z_STREAM_END) && z.avail_out == 0;
	inflateEnd(&z);
	return whole;
}

static void read_swf(void)
{
	static const wchar_t file[] = L"bbr_k.swf";
	size_t length;
	unsigned char* swf = read_all(file, GAME_DATA_SWF_SIZE, &length);
	if (length != GAME_DATA_SWF_SIZE || crc32(0, swf, GAME_DATA_SWF_SIZE) != GAME_DATA_SWF_CRC)
		stop(file, L"is damaged or not the supported version");
	memcpy(bbr_jb_raw, swf, GAME_DATA_SWF_SIZE);
	free(swf);
	const unsigned need = GAME_DATA_SOUNDS_AT + GAME_DATA_SOUNDS_SIZE;   // the game's own SWF, up to the end of its sounds
	unsigned char* game = malloc(need);
	if (game == NULL) stop(file, L"does not fit in this computer's free memory");
	const int good = open_swf(bbr_jb_image, GAME_DATA_INTRO_IMAGE_SIZE, bbr_jb_raw, GAME_DATA_SWF_SIZE)
	                 && open_swf(game, need, bbr_jb_image + GAME_DATA_GAME_AT, GAME_DATA_GAME_SIZE);
	if (good) memcpy(bbr_snd_raw, game + GAME_DATA_SOUNDS_AT, GAME_DATA_SOUNDS_SIZE);
	free(game);
	if (!good || !open_swf(bbr_snd_image, GAME_DATA_SOUNDS_IMAGE_SIZE, bbr_snd_raw, GAME_DATA_SOUNDS_SIZE))
		stop(file, L"could not be unpacked");
}

// After the one-copy check, settings and console (101 to 103), before the start-up code that changes the tables (no number).
__attribute__((constructor(104))) static void game_data_load(void)
{
	make_files();
	for (int i = 0; i < (int) (sizeof(game_tables) / sizeof(game_tables[0])); i++) read_table(i);
	read_swf();
}
