// Gets the game ready the first time: takes the player's own bbr_k.swf and makes the files in game-data that
// win_game_data.c reads. Everything is made in memory and compared with the build's checksums before it is written.
// Then the game itself, unseen, paints its pictures ahead for this PC's screens (BBR_PAINT, tools/patch_sprites.py), so
// that it runs smoothly from the first minute. That part may fail or be skipped: the game then paints while it is played.
// The game starts it when a file is missing. By hand: FirstStart.exe [--quiet] [path to bbr_k.swf] (--quiet: no windows)
// Exit code: 0 ready, 1 the player stopped it, 2 it failed and said why. Check: python -I tools/check_first_start.py
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <atomic>
#include <memory>
#include <string>
#include <thread>
#include <vector>
#include <zlib.h>
#include <common.h>
#include <swf.hpp>
#include "../win_files.h"
#include "game_data.h"
#include "art_tables.h"

using Bytes = std::vector<unsigned char>;
static const wchar_t TITLE[] = L"Burrito Bison Revenge";
static bool quiet;
static std::wstring folder;      // the program's own, with a backslash at the end
static std::atomic<int> done{0};   // of 1000
static std::atomic<int> result{-1};
static std::wstring problem;     // set before result

struct Failed { std::wstring why; };

static bool read_file(const std::wstring& path, Bytes& to, size_t size)   // only a file of exactly this size
{
	FILE* f = _wfopen(path.c_str(), L"rb");
	if (!f) return false;
	to.resize(size + 1);
	const bool whole = fread(to.data(), 1, size + 1, f) == size;
	fclose(f);
	to.resize(size);
	return whole;
}

static bool right_swf(const std::wstring& path, Bytes& to)
{
	return read_file(path, to, GAME_DATA_SWF_SIZE) && crc32(0, to.data(), GAME_DATA_SWF_SIZE) == GAME_DATA_SWF_CRC;
}

static bool nearby_swf(Bytes& to)   // in game-data, or under any name beside the program
{
	if (right_swf(folder + L"game-data\\bbr_k.swf", to)) return true;
	WIN32_FIND_DATAW found;
	HANDLE h = FindFirstFileW((folder + L"*.swf").c_str(), &found);
	if (h == INVALID_HANDLE_VALUE) return false;
	bool good = false;
	do good = right_swf(folder + found.cFileName, to); while (!good && FindNextFileW(h, &found));
	FindClose(h);
	return good;
}

static bool ask_swf(Bytes& to)
{
	const wchar_t* text = L"To get ready, the game needs your own copy of bbr_k.swf, the Flash file of Burrito Bison Revenge from Kongregate.\n\n"
	                      L"Press OK and choose that file. This happens only once.";
	while (MessageBoxW(NULL, text, TITLE, MB_OKCANCEL | MB_ICONINFORMATION | MB_SETFOREGROUND) == IDOK)
	{
		wchar_t path[2000] = L"";
		OPENFILENAMEW o = {};
		o.lStructSize = sizeof o;
		o.lpstrFilter = L"Flash files (*.swf)\0*.swf\0All files\0*.*\0";
		o.lpstrFile = path; o.nMaxFile = 2000;
		o.lpstrTitle = L"Choose bbr_k.swf";
		o.Flags = OFN_FILEMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR;
		if (GetOpenFileNameW(&o) && right_swf(path, to)) return true;
		if (path[0]) text = L"That is not the file this game needs. It has to be bbr_k.swf from Kongregate, unchanged: 8,590,579 bytes.\n\nPress OK to choose another file.";
	}
	return false;
}

// The first `size` bytes of a compressed SWF's uncompressed form.
static Bytes open_swf(const unsigned char* swf, unsigned length, unsigned size)
{
	Bytes to(size);
	memcpy(to.data(), swf, 8); to[0] = 'F';
	z_stream z = {};
	z.next_in = (Bytef*) swf + 8; z.avail_in = length - 8;
	z.next_out = to.data() + 8; z.avail_out = size - 8;
	if (inflateInit(&z) != Z_OK) throw Failed{L"There is not enough free memory."};
	inflate(&z, Z_SYNC_FLUSH);
	const bool whole = z.avail_out == 0;
	inflateEnd(&z);
	if (!whole) throw Failed{L"bbr_k.swf could not be unpacked."};
	return to;
}

static int from, upto;   // which part of `done` the running conversion covers
static void at_byte(size_t at, size_t of) { done = from + (int) ((upto - from) * (double) at / (double) of); }

static std::unique_ptr<SWFRecomp::Context> convert(const unsigned char* swf, unsigned size, bool intro)
{
	auto c = std::make_unique<SWFRecomp::Context>();
	c->swf = swf; c->swf_size = size; c->at_byte = at_byte;
	if (intro) { c->child_movie = true; c->avm2_symbol_prefix = "jb_"; c->char_id_base = 4000; }
	else c->skip_avm1_payload = true;
	auto movie = std::make_unique<SWFRecomp::SWF>(*c);
	movie->parseAllTags(*c);
	movie->finalizeAbcEmit(*c);
	return c;
}

// Where the numbers of a table start in the converter's C text: after "<name>[..] = {" at its definition.
static const char* table_text(const std::string& text, const char* name)
{
	const std::string word = std::string(" ") + name;
	for (size_t at = text.find(word); at != std::string::npos; at = text.find(word, at + 1))
	{
		const char* p = text.c_str() + at + word.size();
		while (*p == '[') { while (*p && *p != ']') p++; if (*p) p++; }
		while (isspace((unsigned char) *p)) p++;
		if (*p != '=') continue;
		for (p++; isspace((unsigned char) *p); p++) {}
		if (*p == '{') return p + 1;
	}
	return nullptr;
}

static bool read_table(const char* p, char kind, unsigned char* to, size_t size)
{
	const size_t step = kind == 'B' ? 1 : kind == 'H' || kind == 'h' ? 2 : 4;
	unsigned char* const end = to + size;
	for (;;)
	{
		while (isspace((unsigned char) *p) || *p == ',' || *p == '{' || (*p == '}' && p[1] != ';')) p++;
		if (*p == '}') return to == end;
		if (to == end) return false;
		char* after;
		if (kind == 'f')
		{
			double v = strtod(p, &after);
			if (after == p) return false;
			if (*after == 'f') after++;
			if (*after == '/')   // a colour is written 17/255.0f
			{
				p = after + 1;
				const double by = strtod(p, &after);
				if (after == p) return false;
				if (*after == 'f') after++;
				v /= by;
			}
			const float f = (float) v;
			memcpy(to, &f, 4);
		}
		else
		{
			const long long v = strtoll(p, &after, 0);
			if (after == p) return false;
			if (*after == 'u') after++;
			memcpy(to, &v, step);
		}
		p = after; to += step;
	}
}

static Bytes as_bytes(std::vector<uint32_t>& words)
{
	const unsigned char* p = (const unsigned char*) words.data();
	Bytes b(p, p + words.size() * 4);
	std::vector<uint32_t>().swap(words);
	return b;
}

static Bytes art_block(const SWFRecomp::Context& c, const std::string& text, const ArtTable* table, size_t size)
{
	Bytes block(size);
	for (; table->name; table++)
	{
		const std::string name = table->name;
		const std::vector<uint32_t>* big = name == "shape_data" ? &c.shape_data : name == "transform_data" ? &c.transform_data : name == "path_data" ? &c.path_data : nullptr;
		bool good;
		if (big)
		{
			good = big->size() * 4 == table->size;
			if (good) memcpy(&block[table->at], big->data(), table->size);
		}
		else
		{
			const char* p = table_text(text, table->name);
			good = p && read_table(p, table->kind, &block[table->at], table->size);
		}
		if (!good) throw Failed{L"The table " + std::wstring(name.begin(), name.end()) + L" came out wrong."};
	}
	return block;
}

// One file of game-data, under a temporary name. Empty text: all went well.
static std::wstring write_file(const std::wstring& name, const unsigned char* data, size_t size)
{
	FILE* f = bbr_open((folder + L"game-data\\" + name + L".tmp").c_str(), "wb");
	if (!f) return L"The folder game-data cannot be written to. Move the game to a folder of your own, such as Documents.";
	const bool good = fwrite(data, 1, size, f) == size;
	return (fclose(f) == 0) && good ? L"" : L"The files could not be written. Is the disk full? The game needs about 300 MB.";
}

static std::wstring pack(const Bytes& data, const wchar_t* file, unsigned size, unsigned columns, unsigned adler)
{
	if (data.size() != size) return std::wstring(file) + L" came out with the wrong size.";
	Bytes turned;
	if (columns > 1)   // column by column packs smaller, see tools/game_data.py
	{
		turned.reserve(size);
		for (unsigned c = 0; c < columns; c++) for (size_t j = c; j < size; j += columns) turned.push_back(data[j]);
	}
	const Bytes& all = columns > 1 ? turned : data;
	if (adler32(adler32(0, NULL, 0), all.data(), size) != adler) return std::wstring(file) + L" came out different from this version's.";
	uLongf length = compressBound(size);
	Bytes packed(length);
	if (compress2(packed.data(), &length, all.data(), size, 6) != Z_OK) return L"There is not enough free memory.";
	return write_file(file, packed.data(), length);
}

static void make_files(const Bytes& swf)
{
	if (!CreateDirectoryW((folder + L"game-data").c_str(), NULL) && GetLastError() != ERROR_ALREADY_EXISTS)
		throw Failed{L"The folder game-data cannot be made here. Move the game to a folder of your own, such as Documents."};
	const Bytes intro_image = open_swf(swf.data(), GAME_DATA_SWF_SIZE, GAME_DATA_INTRO_IMAGE_SIZE);

	from = 0; upto = 60;
	auto intro = convert(swf.data(), GAME_DATA_SWF_SIZE, true);
	Bytes art_intro = art_block(*intro, intro->out_draws.str(), art_intro_tables, ART_INTRO_SIZE);
	Bytes art_intro_timeline = art_block(*intro, intro->timeline, art_intro_timeline_tables, ART_INTRO_TIMELINE_SIZE);
	intro.reset();

	from = 60; upto = 850;
	auto game = convert(intro_image.data() + GAME_DATA_GAME_AT, GAME_DATA_GAME_SIZE, false);
	Bytes art_game = art_block(*game, game->out_draws.str(), art_game_tables, ART_GAME_SIZE);
	Bytes art_game_timeline = art_block(*game, game->timeline, art_game_timeline_tables, ART_GAME_TIMELINE_SIZE);
	Bytes shape_data = as_bytes(game->shape_data), transform_data = as_bytes(game->transform_data), path_data = as_bytes(game->path_data);
	game.reset();
	done = 860;

	std::vector<std::wstring> why, names;
	std::vector<std::thread> work;
#define COUNT(name, file, size, columns, adler) why.emplace_back(), names.push_back(file);
	GAME_TABLES(COUNT)
	int i = 0;
#define PACK(name, file, size, columns, adler) { std::wstring* to = &why[i++]; const Bytes* data = &name; \
	work.emplace_back([=] { try { *to = pack(*data, file, size, columns, adler); } catch (const std::bad_alloc&) { *to = L"There is not enough free memory."; } done += size / 1200000; }); }
	GAME_TABLES(PACK)
	for (auto& t : work) t.join();
	for (auto& w : why) if (!w.empty()) throw Failed{w};
	const std::wstring swf_why = write_file(L"bbr_k.swf", swf.data(), swf.size());
	if (!swf_why.empty()) throw Failed{swf_why};
	names.push_back(L"bbr_k.swf");
	for (auto& name : names)
	{
		const std::wstring path = folder + L"game-data\\" + name;
		if (!MoveFileExW((path + L".tmp").c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING))
			throw Failed{L"The file " + name + L" in game-data is in use by another program."};
	}
	done = 1000;
}

static std::atomic<bool> painting{false}, skip{false};
static std::atomic<int> painted{0};   // of 1000
static std::vector<std::pair<int, int>> sizes;   // of the game's picture: in its first window and on each screen

static BOOL CALLBACK on_screen(HMONITOR, HDC, LPRECT r, LPARAM)
{
	const std::pair<int, int> size(r->right - r->left, r->bottom - r->top);
	if (size.first >= 480 && size.second >= 320 && sizes.size() < 4 && std::find(sizes.begin(), sizes.end(), size) == sizes.end()) sizes.push_back(size);
	return TRUE;
}

static void paint_pictures()
{
	const std::wstring game = folder + L"BurritoBisonRevenge.exe", work = folder + L"game-data\\paint\\";
	if (GetFileAttributesW(game.c_str()) == INVALID_FILE_ATTRIBUTES) return;
	sizes = { { 853, 480 } };
	RECT main = { 0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN) };
	on_screen(NULL, NULL, &main, 0);
	EnumDisplayMonitors(NULL, NULL, on_screen, 0);
	CreateDirectoryW(work.c_str(), NULL);
	DeleteFileW((work + L"sprites.bin").c_str());
	HRSRC list = FindResourceW(NULL, MAKEINTRESOURCEW(2), (LPCWSTR) RT_RCDATA);
	FILE* f = bbr_open((work + L"pictures.txt").c_str(), "wb");
	if (!list || !f) return;
	fwrite(LockResource(LoadResource(NULL, list)), 1, SizeofResource(NULL, list), f);
	fclose(f);
	// the game starts without the player's own switches
	wchar_t* all = GetEnvironmentStringsW();
	std::vector<std::wstring> drop;
	for (const wchar_t* e = all; *e; e += wcslen(e) + 1) if (!_wcsnicmp(e, L"BBR_", 4) || !_wcsnicmp(e, L"SWF_", 4)) drop.emplace_back(e, wcscspn(e, L"="));
	FreeEnvironmentStringsW(all);
	for (auto& e : drop) SetEnvironmentVariableW(e.c_str(), NULL);
	const wchar_t* set[][2] = { { L"BBR_REMOTE", L"1" }, { L"BBR_MUTE", L"1" }, { L"BBR_WIDE", L"1" }, { L"BBR_SPRITES_SEED", L"0" },
	                            { L"BBR_PAINT", L"game-data/paint/pictures.txt" }, { L"SWF_SO_STORE_DIR", L"game-data/paint" } };
	for (auto& s : set) SetEnvironmentVariableW(s[0], s[1]);
	bool good = true;
	for (size_t i = 0; i < sizes.size() && good && !skip; i++)
	{
		SetEnvironmentVariableW(L"BBR_PAINT_FOR", (std::to_wstring(sizes[i].first) + L"x" + std::to_wstring(sizes[i].second)).c_str());
		STARTUPINFOW s = {}; s.cb = sizeof s;
		PROCESS_INFORMATION p;
		std::wstring line = L"\"" + game + L"\"";
		if (!CreateProcessW(game.c_str(), line.data(), NULL, NULL, FALSE, BELOW_NORMAL_PRIORITY_CLASS, NULL, folder.c_str(), &s, &p)) break;
		const ULONGLONG began = GetTickCount64();
		while (WaitForSingleObject(p.hProcess, 200) == WAIT_TIMEOUT)
		{
			const ULONGLONG ms = GetTickCount64() - began;
			painted = (int) ((1000 * i + 1000 * ms / (ms + 15000)) / sizes.size());   // how long it takes is not known: ever slower towards the end
			if (skip || ms > 400000) { TerminateProcess(p.hProcess, 9); WaitForSingleObject(p.hProcess, 5000); }
		}
		DWORD code = 9;
		GetExitCodeProcess(p.hProcess, &code);
		CloseHandle(p.hThread); CloseHandle(p.hProcess);
		good = code == 0;
		if (!good) fprintf(stderr, "first start: painting for %d x %d ended with code %#lx\n", sizes[i].first, sizes[i].second, code);
	}
	if (good && !skip)
	{
		CreateDirectoryW((folder + L"save").c_str(), NULL);
		MoveFileExW((work + L"sprites.bin").c_str(), (folder + L"save\\sprites.bin").c_str(), MOVEFILE_REPLACE_EXISTING);
	}
	DeleteFileW((work + L"sprites.bin").c_str());
	DeleteFileW((work + L"pictures.txt").c_str());
	RemoveDirectoryW(work.c_str());   // stays if the game left something else there
}

static DWORD WINAPI work(void* swf)
{
	try
	{
		make_files(*(const Bytes*) swf);
		painting = true;
		try { paint_pictures(); } catch (...) {}
		result = 0;
	}
	catch (const Failed& f) { problem = f.why; result = 2; }
	catch (const std::bad_alloc&) { problem = L"There is not enough free memory. Close other programs and try again."; result = 2; }
	catch (const std::exception& e) { const std::string s = e.what(); problem = std::wstring(s.begin(), s.end()); result = 2; }
	return 0;
}

static void drop_unfinished()
{
#define DROP(name, file, size, columns, adler) DeleteFileW((folder + L"game-data\\" + file + L".tmp").c_str());
	GAME_TABLES(DROP)
	DeleteFileW((folder + L"game-data\\bbr_k.swf.tmp").c_str());
}

static LRESULT CALLBACK on_message(HWND w, UINT m, WPARAM a, LPARAM b)
{
	if (m == WM_CLOSE && painting)
	{
		if (MessageBoxW(w, L"Skip this and start the game now? It may run less smoothly the first time each part of it is seen.", TITLE, MB_YESNO | MB_ICONQUESTION) == IDYES) skip = true;
		return 0;
	}
	if (m == WM_CLOSE)
	{
		if (MessageBoxW(w, L"Stop getting the game ready? It starts over the next time you open the game.", TITLE, MB_YESNO | MB_ICONQUESTION) == IDYES && result < 0 && !painting)
		{
			drop_unfinished();
			ExitProcess(1);
		}
		return 0;
	}
	if (m == WM_CTLCOLORSTATIC) return (LRESULT) GetSysColorBrush(COLOR_WINDOW);
	return DefWindowProcW(w, m, a, b);
}

static HWND bar, text;
static void show_window(HINSTANCE me)
{
	INITCOMMONCONTROLSEX c = { sizeof c, ICC_PROGRESS_CLASS };
	InitCommonControlsEx(&c);
	WNDCLASSW k = {};
	k.lpfnWndProc = on_message; k.hInstance = me; k.lpszClassName = L"BurritoBisonFirstStart";
	k.hIcon = LoadIconW(me, MAKEINTRESOURCEW(1)); k.hCursor = LoadCursorW(NULL, (LPCWSTR) IDC_ARROW);
	k.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
	RegisterClassW(&k);
	HDC screen = GetDC(NULL);
	const int dpi = GetDeviceCaps(screen, LOGPIXELSX);
	ReleaseDC(NULL, screen);
	auto px = [dpi](int n) { return MulDiv(n, dpi, 96); };
	const DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
	RECT r = { 0, 0, px(420), px(112) };
	AdjustWindowRect(&r, style, FALSE);
	const int wide = r.right - r.left, high = r.bottom - r.top;
	HWND w = CreateWindowW(k.lpszClassName, TITLE, style, (GetSystemMetrics(SM_CXSCREEN) - wide) / 2, (GetSystemMetrics(SM_CYSCREEN) - high) / 2, wide, high, NULL, NULL, me, NULL);
	text = CreateWindowW(L"STATIC", L"Getting the game ready from your bbr_k.swf.\nThis happens only once and takes a few minutes.", WS_CHILD | WS_VISIBLE, px(20), px(18), px(380), px(40), w, NULL, me, NULL);
	bar = CreateWindowW(PROGRESS_CLASSW, NULL, WS_CHILD | WS_VISIBLE, px(20), px(70), px(380), px(20), w, NULL, me, NULL);
	SendMessageW(bar, PBM_SETRANGE32, 0, 1000);
	NONCLIENTMETRICSW n = {}; n.cbSize = sizeof n;
	if (SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof n, &n, 0)) SendMessageW(text, WM_SETFONT, (WPARAM) CreateFontIndirectW(&n.lfMessageFont), TRUE);
	ShowWindow(w, SW_SHOWNORMAL);
	SetForegroundWindow(w);
}

int WINAPI wWinMain(HINSTANCE me, HINSTANCE, PWSTR, int)
{
	wchar_t own[1000];
	const DWORD n = GetModuleFileNameW(NULL, own, 1000);
	wchar_t* name = n > 0 && n < 1000 ? wcsrchr(own, L'\\') : NULL;
	int count; wchar_t** args = CommandLineToArgvW(GetCommandLineW(), &count);
	const wchar_t* given = nullptr;
	for (int i = 1; args && i < count; i++) if (!wcscmp(args[i], L"--quiet")) quiet = true; else given = args[i];
	auto fail = [](const std::wstring& why)
	{
		fprintf(stderr, "ERROR first start: %ls\n", why.c_str());
		if (!quiet) MessageBoxW(NULL, (L"The game could not be made ready.\n\n" + why).c_str(), TITLE, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
		return 2;
	};
	if (!name) return fail(L"The path to the game's folder is too long.");
	folder.assign(own, name + 1);
	Bytes swf;
	if (!(given ? right_swf(given, swf) : nearby_swf(swf)))
	{
		if (quiet) return fail(L"no bbr_k.swf found");
		if (!ask_swf(swf)) return 1;
	}
	if (!quiet) show_window(me);
	HANDLE thread = CreateThread(NULL, 64 << 20, work, &swf, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
	if (!thread) return fail(L"There is not enough free memory.");
	for (bool said = false;;)
	{
		const DWORD woken = MsgWaitForMultipleObjects(1, &thread, FALSE, 200, QS_ALLINPUT);
		if (woken == WAIT_OBJECT_0) break;
		MSG m;
		while (PeekMessageW(&m, NULL, 0, 0, PM_REMOVE)) { TranslateMessage(&m); DispatchMessageW(&m); }
		if (!bar) continue;
		SendMessageW(bar, PBM_SETPOS, (WPARAM) (painting ? 600 + painted * 4 / 10 : done * 6 / 10), 0);
		if (painting && !said) { said = true; SetWindowTextW(text, L"Getting the graphics ready. This only happens once.\nThe game starts by itself after this."); }
	}
	if (result == 0) { fflush(stdout); ExitProcess(0); }
	drop_unfinished();
	return fail(problem);
}
