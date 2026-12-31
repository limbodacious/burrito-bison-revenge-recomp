// The save files (the runtime's SharedObject store, tools/patch_gaps.py) and the import of a Flash Player save.
// They are kept in the folder "save" beside the program, so progress goes where the game folder goes.
//
// A save is written beside the old one (.tmp), put on the disk and only then given its name, so the file is
// always a whole old one or a whole new one. The one before is also kept (.bak) in case the file is damaged.
//
// The import, done once before the first save is read:
//  - a .sol file of this game dropped beside the program or in save/ replaces the port's (renamed *.imported);
//  - otherwise the furthest Flash Player save on this PC is taken, when there is none here or it is further
//    than the one here (save/flash-import.txt then records it, and it is not looked for again).
// The port's files are copied to save/backup-<date>-<time>/ first. Flash Player's own files are only read.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <io.h>
#include "win_files.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <zlib.h>
#include <amf_lso.h>

#define PATH_W 1024
#define SAVE_MAX (4u << 20)   // far above any real save

static int testing(void) { return getenv("BBR_PLAY") || getenv("BBR_STEP") || getenv("BBR_REMOTE"); }

// --- where -------------------------------------------------------------------
// The save folder as a wide path: a folder whose name is outside the Windows code page (another language, an
// emoji) has no working narrow path. 1: it is the one beside the program; 0: SWF_SO_STORE_DIR names another.
static int save_dir(wchar_t* out, wchar_t* exe_dir)
{
	DWORD w = GetModuleFileNameW(NULL, exe_dir, PATH_W - 320);
	if (!w || w >= PATH_W - 320) return -1;
	while (w > 0 && exe_dir[w - 1] != L'\\') w--;
	if (!w) return -1;
	exe_dir[w] = 0;
	const char* set = getenv("SWF_SO_STORE_DIR");
	const int unlocked = set != NULL && !strcmp(set, "save-unlocked");   // unlock_all in settings.ini
	if (set == NULL || unlocked || !strcmp(set, "save"))
	{
		_snwprintf(out, PATH_W, L"%ls%ls", exe_dir, unlocked ? L"save-unlocked" : L"save");
		return 1;
	}
	wchar_t custom[PATH_W];
	if (!MultiByteToWideChar(CP_ACP, 0, set, -1, custom, PATH_W)) return -1;
	DWORD n = GetFullPathNameW(custom, PATH_W, out, NULL);
	if (n < 3 || n >= PATH_W - 320 || out[1] != L':' || wcschr(out + 2, L':')) return -1;
	return 0;
}

// The runtime has already percent-encoded the key. Reject a missing or
// truncated folder, a redirected save directory, and any other game's key.
static int wide_path(const char* path, wchar_t* out)
{
	wchar_t dir[PATH_W], exe[PATH_W], leaf[300];
	const char* slash = strrchr(path, '/');
	if (!slash || strncmp(slash + 1, "localhost%2Ftest.swf%2F", sizeof("localhost%2Ftest.swf%2F") - 1)
	    || strpbrk(slash + 1, "\\:*?<>|\"") || save_dir(dir, exe) < 0) return 0;
	CreateDirectoryW(dir, NULL);
	if (!bbr_directory(dir) || !MultiByteToWideChar(CP_ACP, 0, slash + 1, -1, leaf, 300)) return 0;
	return _snwprintf(out, PATH_W, L"%ls\\%ls", dir, leaf) > 0;
}

static int exists(const wchar_t* path) { return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES; }

// --- files -------------------------------------------------------------------
// Reads a whole file (free() *out). 0: there is none, or it cannot be read.
static int read_file(const wchar_t* path, unsigned char** out, size_t* n)
{
	*out = NULL;
	*n = 0;
	FILE* f = bbr_open(path, "rb");
	for (int i = 0; f == NULL && i < 50 && exists(path); i++)
	{
		Sleep(10);   // there, but held by another program (a virus scanner)
		f = bbr_open(path, "rb");
	}
	if (f == NULL) return 0;
	unsigned char* b = NULL;
	size_t len = 0, cap = 0, got = 1;
	int bad = 0;
	while (got > 0 && !bad)
	{
		if (len == cap)
		{
			cap = cap ? cap * 2 : 8192;
			unsigned char* more = cap <= SAVE_MAX ? realloc(b, cap) : NULL;
			if (more == NULL) { bad = 1; break; }
			b = more;
		}
		got = fread(b + len, 1, cap - len, f);
		len += got;
	}
	if (ferror(f)) bad = 1;
	fclose(f);
	if (bad) { free(b); return 0; }
	*out = b;
	*n = len;
	return 1;
}

// Is it all there: the header reads and the length written in it is the file's.
static int whole(const unsigned char* b, size_t n)
{
	int format;
	const unsigned char* body;
	size_t body_len;
	return b != NULL && amf_lso_parse(b, n, &format, &body, &body_len)
	       && (((size_t) b[2] << 24) | ((size_t) b[3] << 16) | ((size_t) b[4] << 8) | b[5]) == n - 6;
}

static int valid_save(const wchar_t* path, const unsigned char* bytes, size_t len);

static int replace_file(const wchar_t* path, const unsigned char* bytes, size_t len)
{
	wchar_t tmp[PATH_W + 48];
	_snwprintf(tmp, PATH_W + 48, L"%ls.%lu.%llu.tmp", path, GetCurrentProcessId(), GetTickCount64());
	FILE* f = bbr_open(tmp, "wbx");
	if (!f) return 0;
	int ok = fwrite(bytes, 1, len, f) == len && fflush(f) == 0 && _commit(_fileno(f)) == 0;
	if (fclose(f) != 0 || !ok) return 0;
	for (int i = 0; i < 20; i++)
	{
		if (i > 0) Sleep(10);
		if (MoveFileExW(tmp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) return 1;
	}
	return 0;
}

static int write_file(const wchar_t* path, const unsigned char* bytes, size_t len)
{
	if (!len || len >= SAVE_MAX || !whole(bytes, len)) return 0;
	if (exists(path))
	{
		unsigned char* old;
		size_t old_n;
		if (!read_file(path, &old, &old_n)) return 0;
		wchar_t bak[PATH_W + 8];
		_snwprintf(bak, PATH_W + 8, L"%ls.bak", path);
		int ok = !valid_save(path, old, old_n) || replace_file(bak, old, old_n);
		free(old);
		if (!ok) return 0;
	}
	return replace_file(path, bytes, len);
}

// --- what a file of this game holds --------------------------------------------
// The game keeps each save as one property, "string": zlib text in base64. Returns that text (free() it).
static char* save_text(const unsigned char* file, size_t n)
{
	int format;
	const unsigned char* p;
	size_t len;
	if (!whole(file, n) || !amf_lso_parse(file, n, &format, &p, &len)) return NULL;
	// This game writes exactly one inline field. Reject extra AMF values,
	// object references and trailing bytes before the generic VM sees them.
	const int amf3 = format == AMF_LSO_FORMAT_AMF3;
	const size_t at = amf3 ? 1 : 2;
	if (len < at + 9 || (amf3 ? p[0] != 13 : p[0] || p[1] != 6)
	    || memcmp(p + at, "string", 6) || p[len - 1] != 0) return NULL;
	size_t i = at + 6, count = 0;
	const int marker = p[i++];
	if (amf3)
	{
		if (marker != 6) return NULL;
		unsigned v = 0;
		for (int k = 0; k < 4; k++)
		{
			if (i >= len) return NULL;
			unsigned c = p[i++];
			if (k == 3) { v = v << 8 | c; break; }
			v = v << 7 | (c & 127);
			if (c < 128) break;
		}
		if (!(v & 1)) return NULL;
		count = v >> 1;
	}
	else
	{
		int bytes = marker == 2 ? 2 : marker == 12 ? 4 : 0;
		if (!bytes || len - i < (size_t) bytes) return NULL;
		while (bytes--) count = count << 8 | p[i++];
	}
	if (!count || count != len - i - 1) return NULL;
	unsigned char* packed = malloc(count);
	if (packed == NULL) return NULL;
	size_t packed_n = 0;
	unsigned bits = 0;
	int have = 0;
	for (size_t k = 0; k < count; k++)
	{
		const int c = p[i + k];
		const int d = c >= 'A' && c <= 'Z' ? c - 'A' : c >= 'a' && c <= 'z' ? c - 'a' + 26
		            : c >= '0' && c <= '9' ? c - '0' + 52 : c == '+' ? 62 : c == '/' ? 63 : -1;
		if (d < 0) {
			if (c == '=' && k + 2 >= count) continue;
			if (c == '\r' || c == '\n') continue;
			free(packed);
			return NULL;
		}
		bits = bits << 6 | (unsigned) d;
		have += 6;
		if (have >= 8) { have -= 8; packed[packed_n++] = (unsigned char) (bits >> have); }
	}
	uLongf size = SAVE_MAX;
	char* text = malloc(SAVE_MAX + 1);
	if (text != NULL && uncompress((Bytef*) text, &size, packed, (uLong) packed_n) == Z_OK)
	{
		free(packed);
		text[size] = 0;
		return text;
	}
	free(text);
	free(packed);
	return NULL;
}

static const struct { const char* name; const char* mark; } KINDS[] = {
	{ "achievements", "__TAG__missionLevel=" },
	{ "settingsO", "__TAG__myAccessKey=settings<" },
	{ "storyParamsO", "__TAG__fourthOpponentAvailable=" },   // last: an import cut short is done again
};
enum { KIND_COUNT = 3, STORY = 2 };

// Which save of this game a .sol file is, by the name inside it and what it holds. -1: none.
static int kind_of(const unsigned char* b, size_t n)
{
	if (b == NULL || n < 18) return -1;
	const size_t len = (size_t) b[16] << 8 | b[17];
	if (18 + len > n) return -1;
	for (int k = 0; k < KIND_COUNT; k++)
	{
		if (len != strlen(KINDS[k].name) || memcmp(b + 18, KINDS[k].name, len) != 0) continue;
		char* text = save_text(b, n);
		const int ok = text != NULL && strstr(text, KINDS[k].mark) != NULL;
		free(text);
		return ok ? k : -1;
	}
	return -1;
}

static int valid_save(const wchar_t* path, const unsigned char* bytes, size_t len)
{
	const int k = kind_of(bytes, len);
	const wchar_t* leaf = wcsrchr(path, L'\\');
	if (k < 0 || !leaf) return 0;
	wchar_t expected[80];
	_snwprintf(expected, 80, L"localhost%%2Ftest.swf%%2F%hs", KINDS[k].name);
	return wcscmp(leaf + 1, expected) == 0;
}

// How far a story save is: the game finished, then upgrade levels bought, then the longest flight.
typedef struct { int finished; long long levels; double distance; } Progress;

static Progress progress_of(const char* text)
{
	Progress g = { strstr(text, "__TAG__finishedGame=__true__") != NULL, 0, 0 };
	for (const char* s = text; (s = strstr(s, "Lvl=")) != NULL; s += 4) g.levels += strtol(s + 4, NULL, 10);
	const char* d = strstr(text, "__TAG__maxDistance=");
	if (d != NULL) g.distance = atof(d + 19);
	return g;
}

static int further(Progress a, Progress b)
{
	if (a.finished != b.finished) return a.finished > b.finished;
	if (a.levels != b.levels) return a.levels > b.levels;
	return a.distance > b.distance;
}

// --- the Flash Player save on this PC -------------------------------------------
typedef struct { wchar_t dir[PATH_W]; Progress how; FILETIME at; int found; } Best;

// Looks below dir for folders with a storyParamsO.sol of this game. Only files of that name are opened.
static void look(const wchar_t* dir, int depth, Best* best)
{
	wchar_t path[PATH_W];
	WIN32_FIND_DATAW d;
	if ((!depth && !bbr_directory(dir)) || _snwprintf(path, PATH_W, L"%ls\\*", dir) < 0) return;
	path[PATH_W - 1] = 0;
	HANDLE h = FindFirstFileW(path, &d);
	if (h == INVALID_HANDLE_VALUE) return;
	do
	{
		if (wcscmp(d.cFileName, L".") == 0 || wcscmp(d.cFileName, L"..") == 0) continue;
		if (_snwprintf(path, PATH_W, L"%ls\\%ls", dir, d.cFileName) < 0) continue;
		path[PATH_W - 1] = 0;
		if (d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
		{
			if (depth < 24 && !(d.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) look(path, depth + 1, best);
			continue;
		}
		if (_wcsicmp(d.cFileName, L"storyParamsO.sol") != 0) continue;
		unsigned char* b;
		size_t n;
		if (read_file(path, &b, &n) && kind_of(b, n) == STORY)
		{
			char* text = save_text(b, n);
			if (!text) { free(b); continue; }
			const Progress how = progress_of(text);
			free(text);
			if (!best->found || further(how, best->how)
			    || (!further(best->how, how) && CompareFileTime(&d.ftLastWriteTime, &best->at) > 0))
			{
				wcscpy(best->dir, dir);
				best->how = how;
				best->at = d.ftLastWriteTime;
				best->found = 1;
			}
		}
		free(b);
	} while (FindNextFileW(h, &d));
	FindClose(h);
}

// Flash Player (also as Flashpoint runs it), the one built into Chromium browsers, and Ruffle.
static void look_everywhere(Best* best)
{
	wchar_t roaming[PATH_W] = L"", local[PATH_W] = L"", path[PATH_W];
	const DWORD r = GetEnvironmentVariableW(L"APPDATA", roaming, PATH_W - 200);
	const DWORD l = GetEnvironmentVariableW(L"LOCALAPPDATA", local, PATH_W - 200);
	if (r > 2 && r < PATH_W - 200 && roaming[1] == L':' && roaming[2] == L'\\')
	{
		_snwprintf(path, PATH_W, L"%ls\\Macromedia\\Flash Player\\#SharedObjects", roaming);
		look(path, 0, best);
		_snwprintf(path, PATH_W, L"%ls\\ruffle\\SharedObjects", roaming);
		look(path, 0, best);
	}
	if (l < 3 || l >= PATH_W - 200 || local[1] != L':' || local[2] != L'\\') return;
	_snwprintf(path, PATH_W, L"%ls\\ruffle\\SharedObjects", local);
	look(path, 0, best);
	static const wchar_t* browsers[] = { L"Google\\Chrome", L"Microsoft\\Edge", L"BraveSoftware\\Brave-Browser" };
	for (int i = 0; i < 3; i++)
	{
		wchar_t users[PATH_W];
		WIN32_FIND_DATAW d;
		_snwprintf(users, PATH_W, L"%ls\\%ls\\User Data", local, browsers[i]);
		_snwprintf(path, PATH_W, L"%ls\\*", users);
		HANDLE h = FindFirstFileW(path, &d);
		if (h == INVALID_HANDLE_VALUE) continue;
		do
		{
			if (!(d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || (d.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) || d.cFileName[0] == L'.') continue;
			_snwprintf(path, PATH_W, L"%ls\\%ls\\Pepper Data\\Shockwave Flash\\WritableRoot\\#SharedObjects",
			           users, d.cFileName);
			path[PATH_W - 1] = 0;
			look(path, 0, best);
		} while (FindNextFileW(h, &d));
		FindClose(h);
	}
}

// --- the import -----------------------------------------------------------------
typedef struct { unsigned char* bytes; size_t n; wchar_t from[PATH_W]; FILETIME at; } Found;

// Copies the port's files (names starting with prefix) to save/backup-<now>/. 1: all of them, or there are none.
static int back_up(const wchar_t* save, const wchar_t* prefix)
{
	wchar_t path[PATH_W], to[PATH_W], folder[PATH_W] = L"";
	WIN32_FIND_DATAW d;
	_snwprintf(path, PATH_W, L"%ls\\%ls*", save, prefix);
	HANDLE h = FindFirstFileW(path, &d);
	if (h == INVALID_HANDLE_VALUE) return GetLastError() == ERROR_FILE_NOT_FOUND;
	int ok = 1;
	do
	{
		if (folder[0] == 0)
		{
			SYSTEMTIME t;
			GetLocalTime(&t);
			_snwprintf(folder, PATH_W, L"%ls\\backup-%04d%02d%02d-%02d%02d%02d", save,
			           t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
			if (!CreateDirectoryW(folder, NULL)) { ok = 0; break; }
		}
		_snwprintf(path, PATH_W, L"%ls\\%ls", save, d.cFileName);
		_snwprintf(to, PATH_W, L"%ls\\%ls", folder, d.cFileName);
		path[PATH_W - 1] = to[PATH_W - 1] = 0;
		if ((d.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) || !CopyFileW(path, to, TRUE)) ok = 0;
	} while (FindNextFileW(h, &d));
	if (GetLastError() != ERROR_NO_MORE_FILES) ok = 0;
	FindClose(h);
	return ok;
}

// The .sol files of this game dropped in one folder, the newest of each kind.
static void dropped_in(const wchar_t* dir, Found* got)
{
	wchar_t path[PATH_W];
	WIN32_FIND_DATAW d;
	_snwprintf(path, PATH_W, L"%ls\\*.sol", dir);
	path[PATH_W - 1] = 0;
	HANDLE h = FindFirstFileW(path, &d);
	if (h == INVALID_HANDLE_VALUE) return;
	do
	{
		_snwprintf(path, PATH_W, L"%ls\\%ls", dir, d.cFileName);
		path[PATH_W - 1] = 0;
		unsigned char* b;
		size_t n;
		const int k = read_file(path, &b, &n) ? kind_of(b, n) : -1;
		if (k < 0) fprintf(stderr, "save: %ls is not a save of this game\n", d.cFileName);
		if (k < 0 || (got[k].bytes != NULL && CompareFileTime(&d.ftLastWriteTime, &got[k].at) <= 0)) { free(b); continue; }
		free(got[k].bytes);
		got[k].bytes = b;
		got[k].n = n;
		got[k].at = d.ftLastWriteTime;
		wcscpy(got[k].from, path);
	} while (FindNextFileW(h, &d));
	FindClose(h);
}

// A dropped file is read once: it is renamed, never deleted. 0: it could not be, so it is left alone.
static int set_aside(const wchar_t* from)
{
	wchar_t to[PATH_W + 32];
	for (int i = 1; i < 100; i++)
	{
		if (i == 1) _snwprintf(to, PATH_W + 32, L"%ls.imported", from);
		else _snwprintf(to, PATH_W + 32, L"%ls.imported%d", from, i);
		if (!exists(to)) return MoveFileW(from, to) != 0;
	}
	return 0;
}

static void write_record(const wchar_t* path, const char* what)
{
	replace_file(path, (const unsigned char*) what, strlen(what));
}

static void import(const wchar_t* save, const wchar_t* exe, int beside_exe, const wchar_t* prefix)
{
	wchar_t port[KIND_COUNT][PATH_W], record[PATH_W];
	int have = 0;
	for (int k = 0; k < KIND_COUNT; k++)
	{
		_snwprintf(port[k], PATH_W, L"%ls\\%ls%hs", save, prefix, KINDS[k].name);
		port[k][PATH_W - 1] = 0;
		have |= exists(port[k]);
	}
	_snwprintf(record, PATH_W, L"%ls\\flash-import.txt", save);
	static Found got[KIND_COUNT];
	dropped_in(save, got);
	if (beside_exe) dropped_in(exe, got);
	int dropped = 0;
	for (int k = 0; k < KIND_COUNT; k++) dropped |= got[k].bytes != NULL;

	if (!dropped)
	{
		// Test runs keep to their own save folder.
		if (!beside_exe || testing() || exists(record)) return;
		static Best best;
		look_everywhere(&best);
		if (!best.found) return;   // looked for again at the next start
		unsigned char* b;
		size_t n;
		if (read_file(port[STORY], &b, &n))
		{
			char* text = save_text(b, n);
			const int keep = text != NULL && !further(best.how, progress_of(text));
			free(text);
			free(b);
			if (keep) { write_record(record, "Kept the progress here: the Flash save is not further."); return; }
		}
		for (int k = 0; k < KIND_COUNT; k++)
		{
			_snwprintf(got[k].from, PATH_W, L"%ls\\%hs.sol", best.dir, KINDS[k].name);
			got[k].from[PATH_W - 1] = 0;
			if (read_file(got[k].from, &got[k].bytes, &got[k].n) && kind_of(got[k].bytes, got[k].n) != k)
			{
				free(got[k].bytes);
				got[k].bytes = NULL;
			}
		}
	}
	if (have && !back_up(save, prefix))
		fprintf(stderr, "save: no backup could be made, so nothing was imported\n");
	else
	{
		int ok = 1;
		for (int k = 0; k < KIND_COUNT; k++)
			if (got[k].bytes != NULL)
			{
				if (!write_file(port[k], got[k].bytes, got[k].n)
				    || (dropped && !set_aside(got[k].from))) { ok = 0; break; }
			}
		if (ok) write_record(record, "Imported a Flash save.");
		else fprintf(stderr, "save: import incomplete. Check the save folder and backup.\n");
	}
	for (int k = 0; k < KIND_COUNT; k++) { free(got[k].bytes); got[k].bytes = NULL; }
}

// --- the store (called by the runtime) --------------------------------------------
// Before the first save is read. The port's file names are the runtime's key, "localhost%2Ftest.swf%2F<name>".
static void import_once(const char* path)
{
	static int done;
	if (done) return;
	done = 1;
	const char* leaf = strrchr(path, '/');
	leaf = leaf != NULL ? leaf + 1 : path;
	const char* end = leaf;
	for (const char* s = leaf; (s = strstr(s, "%2F")) != NULL; s += 3) end = s + 3;
	wchar_t save[PATH_W], exe[PATH_W], prefix[300];
	const int beside_exe = save_dir(save, exe);
	if (beside_exe < 0 || !bbr_directory(save)) return;
	_snwprintf(prefix, 300, L"%.*hs", (int) (end - leaf), leaf);
	prefix[299] = 0;
	CreateDirectoryW(save, NULL);
	import(save, exe, beside_exe, prefix);
}

unsigned char* win_save_load(const char* path, size_t* out_len)
{
	*out_len = 0;
	wchar_t main_file[PATH_W], other[PATH_W + 8];
	if (!wide_path(path, main_file)) return NULL;
	import_once(path);
	// Never saved, or the player deleted it to start again.
	if (!exists(main_file)) return NULL;
	unsigned char* b;
	size_t n;
	int read = read_file(main_file, &b, &n);
	if (read && valid_save(main_file, b, n)) { *out_len = n; return b; }
	free(b);
	fprintf(stderr, "save: file %s, trying the one before\n", read ? "is damaged" : "cannot be read");
	int damaged = read;
	if (damaged)
	{
		_snwprintf(other, PATH_W + 8, L"%ls.bad", main_file);
		damaged = CopyFileW(main_file, other, TRUE) != 0;   // restore on disk only if the damaged file was preserved
	}
	_snwprintf(other, PATH_W + 8, L"%ls.bak", main_file);
	if (read_file(other, &b, &n) && valid_save(main_file, b, n))
	{
		if (damaged) replace_file(main_file, b, n);
		*out_len = n;
		return b;
	}
	free(b);
	return NULL;
}

int win_save_put(const char* path, const unsigned char* bytes, size_t len)
{
	wchar_t main_file[PATH_W];
	const int ok = wide_path(path, main_file) && write_file(main_file, bytes, len);
	static int told;
	if (!ok)
	{
		fprintf(stderr, "save: could not write progress\n");
		if (!told && !testing())
			MessageBoxW(NULL, L"Your progress could not be saved.\n\nMove the game folder to a place you can write to, "
			            L"such as Documents, and check that the disk is not full.", L"Burrito Bison Revenge",
			            MB_OK | MB_ICONWARNING | MB_SETFOREGROUND);
		told = 1;
	}
	return ok;
}

// SharedObject.clear(): the game asks for this save to be gone, with its spares.
void win_save_remove(const char* path)
{
	wchar_t main_file[PATH_W], other[PATH_W + 8];
	if (!wide_path(path, main_file)) return;
	_snwprintf(other, PATH_W + 8, L"%ls.bak", main_file);
	DeleteFileW(other);
	_snwprintf(other, PATH_W + 8, L"%ls.tmp", main_file);
	DeleteFileW(other);
	DeleteFileW(main_file);
}
