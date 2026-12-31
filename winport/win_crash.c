// The crash recorder. When the game stops, freezes, or turns out to have vanished last time, one report is added to
// crash-report.txt beside the program: what kind of stop it was, in plain words, and what led up to it.
// It keeps in memory: the last frames sent to the graphics chip (each drawing step, and whether the chip finished
// them), slow moments, and memory, processor and frames every 5 seconds.
// Windows' own log is asked whether the graphics driver was reset. Off in test runs, unless BBR_CRASHLOG=1.
#define COBJMACROS
#include <windows.h>
#include "win_files.h"
#include <psapi.h>
#include <winevt.h>
#include <dxgi1_4.h>
#include <io.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define SHOTS 8            // frames remembered
#define PASSES 96          // drawing steps remembered of each
#define LATE_MS 1500       // a frame the chip took longer over counts as never finished: Windows resets it at 2 s
#define SAMPLES 120        // 5 seconds each
#define FREEZE_S 10
#define TICK_MS 100        // how often the watcher looks
#define STALL_MS 700       // the Intel shop freeze: written down while the chip is stuck, before Windows resets it at 2 s
#define STALLS_MAX 5


extern unsigned win_keep_painted, win_keep_left;   // win_platform.c

typedef struct
{
	unsigned id, steps, painted, left;
	unsigned long long kb, corners;
	int state;                     // 0 being put together, 1 being sent, 2 sent
	double began, sent, done;      // ms since the start; done 0 = the chip has not said so
	const char* step[PASSES];      // fixed strings
	char unsent[PASSES];           // belongs to a glow layer that was left out
} Shot;
typedef struct { double at; unsigned own_mb, own_ram_mb, free_mb, chip_mb; int cpu, frames, worst, chip_worst; unsigned painted, left; } Sample;

static int on;
static char folder[MAX_PATH + 32];
static double t_zero, t_unit;
static Shot shot[SHOTS]; static unsigned shot_at;
static Sample sample[SAMPLES]; static unsigned samples;

static char slow[8][240]; static unsigned slows;
static volatile LONG frames, worst_ms, chip_worst_ms, closing, reported;
static volatile double input_at; static volatile int click_x = -1, click_y = -1; static volatile double click_at;
static char chip[160] = "unknown";
static HANDLE main_thread, wake, finished;
static DWORD main_id;
static struct { const char* cause; int kind; EXCEPTION_RECORD error; int has_error; ULONG64 ip, sp; } what;
enum { K_CHIP, K_CRASH, K_FREEZE };

static const char* beside(const char* name);
static FILE* report(const char* name, const char* mode);
static void put(FILE* f, const char* form, ...);
static void head(FILE* f, const char* title);
static unsigned stall_id;
static volatile LONG stalled;

static double ms(void)
{
	LARGE_INTEGER t;
	QueryPerformanceCounter(&t);
	return t.QuadPart * t_unit - t_zero;
}

static const char* beside(const char* name)
{
	static __thread char path[MAX_PATH + 64];
	snprintf(path, sizeof(path), "%s%s", folder, name);
	return path;
}

extern int win_logs(void);   // win_settings.c
static FILE* report(const char* name, const char* mode) { return win_logs() ? bbr_open_a(beside(name), mode) : NULL; }

// --- what the renderer and the game tell it ---------------------------------
void win_crash_step(const char* label)
{
	Shot* s = &shot[shot_at % SHOTS];
	if (s->state != 0) return;
	if (s->steps == 0) s->began = ms();
	if (s->steps < PASSES) { s->step[s->steps] = label != NULL ? label : "unnamed"; s->unsent[s->steps] = 0; }
	s->steps++;
}
unsigned win_crash_at(void) { return shot[shot_at % SHOTS].steps; }
void win_crash_left_out(unsigned from, unsigned to)
{
	Shot* s = &shot[shot_at % SHOTS];
	for (unsigned i = from; i < to && i < PASSES; i++) s->unsent[i] = 1;
}
unsigned win_crash_sending(void)
{
	Shot* s = &shot[shot_at % SHOTS];
	static unsigned painted, left;
	s->painted = win_keep_painted - painted; s->left = win_keep_left - left;
	painted = win_keep_painted; left = win_keep_left;
	s->state = 1;
	s->sent = ms();
	return s->id;
}
void win_crash_sent(void)
{
	shot[shot_at % SHOTS].state = 2;
	shot_at++;
	Shot* s = &shot[shot_at % SHOTS];
	memset(s, 0, sizeof(*s));
	s->id = shot_at;
}
void win_crash_done(unsigned id)   // the chip finished it
{
	Shot* s = &shot[id % SHOTS];
	if (s->id == id && s->state != 0 && s->done == 0)
	{
		s->done = ms();
		if (s->done - s->sent > chip_worst_ms) chip_worst_ms = (LONG) (s->done - s->sent);
		if (id == stall_id && InterlockedExchange(&stalled, 0))
		{
			FILE* f = report("crash-report.txt", "a");
			if (f != NULL) { put(f, "  (Frame %u finished after all, %.0f ms after it was sent.)\n\n", id, s->done - s->sent); fclose(f); }
		}
	}
}
void win_crash_load(unsigned long long kb, unsigned long long corners)   // of the frame sent last
{
	if (shot_at == 0) return;
	Shot* s = &shot[(shot_at - 1) % SHOTS];
	s->kb = kb; s->corners = corners;
}
void win_crash_chip(const char* name) { snprintf(chip, sizeof(chip), "%s", name); }
void win_crash_frame(double took)
{
	InterlockedIncrement(&frames);
	if (took > worst_ms) worst_ms = (LONG) took;
}
void win_crash_slow(const char* line) { snprintf(slow[slows % 8], sizeof(slow[0]), "%s", line); slows++; }
void win_crash_input(int click, int x, int y)
{
	input_at = ms();
	if (click) { click_at = input_at; click_x = x; click_y = y; }
}

// --- names for places in the code -------------------------------------------
typedef struct { char* syms; char* names; DWORD count, names_len, base_of[96]; WORD sections; } Names;
static Names own_names;
static void read_names(void)   // the program's own function names, from its file (the processor-drawn one has none)
{
	char path[MAX_PATH];
	DWORD length = GetModuleFileNameA(NULL, path, MAX_PATH);
	if (!length || length >= MAX_PATH) return;
	FILE* f = fopen(path, "rb");
	if (f == NULL) return;
	IMAGE_DOS_HEADER d; IMAGE_NT_HEADERS64 n;
	if (fread(&d, sizeof(d), 1, f) == 1 && fseek(f, d.e_lfanew, SEEK_SET) == 0 && fread(&n, sizeof(n), 1, f) == 1
	    && n.FileHeader.PointerToSymbolTable != 0 && n.FileHeader.NumberOfSections <= 96)
	{
		own_names.sections = n.FileHeader.NumberOfSections;
		for (int i = 0; i < own_names.sections; i++)
		{
			IMAGE_SECTION_HEADER s;
			if (fread(&s, sizeof(s), 1, f) != 1) goto out;
			own_names.base_of[i] = s.VirtualAddress;
		}
		const size_t size = (size_t) n.FileHeader.NumberOfSymbols * 18;
		DWORD len = 0;
		if (_fseeki64(f, n.FileHeader.PointerToSymbolTable, SEEK_SET) != 0) goto out;
		if (size > (64u << 20)) goto out;
		own_names.syms = malloc(size);
		if (own_names.syms == NULL || fread(own_names.syms, 1, size, f) != size || fread(&len, 4, 1, f) != 1 || len < 4) goto out;
		if (len > (64u << 20)) goto out;
		own_names.names_len = len;
		own_names.names = calloc(1, (size_t) len + 1);
		if (own_names.names != NULL && fread(own_names.names + 4, 1, len - 4, f) == len - 4) own_names.count = n.FileHeader.NumberOfSymbols;
	}
out:
	fclose(f);
}
static void place(ULONG64 at, char* out, size_t size)
{
	MEMORY_BASIC_INFORMATION m;
	char path[MAX_PATH] = "?";
	if (!VirtualQuery((void*) (uintptr_t) at, &m, sizeof(m)) || m.Type != MEM_IMAGE) { snprintf(out, size, "%016llx (no program there)", at); return; }
	if (GetModuleFileNameA((HMODULE) m.AllocationBase, path, MAX_PATH) >= MAX_PATH) strcpy(path, "?");
	const char* file = strrchr(path, '\\') != NULL ? strrchr(path, '\\') + 1 : path;
	const DWORD rva = (DWORD) (at - (ULONG64) (uintptr_t) m.AllocationBase);
	int n = snprintf(out, size, "%s+0x%lx", file, rva);
	if (m.AllocationBase != (void*) GetModuleHandleA(NULL)) return;
	DWORD best = 0; const char* sym = NULL;
	for (DWORD i = 0; i < own_names.count; )
	{
		const char* s = own_names.syms + (size_t) i * 18;
		DWORD value; SHORT sec; WORD type;
		memcpy(&value, s + 8, 4); memcpy(&sec, s + 12, 2); memcpy(&type, s + 14, 2);
		if (sec > 0 && sec <= own_names.sections && type == 0x20)
		{
			const DWORD v = own_names.base_of[sec - 1] + value;
			if (v <= rva && v >= best) { best = v; sym = s; }
		}
		i += 1 + (BYTE) s[17];
	}
	if (sym == NULL || n < 0 || (size_t) n >= size) return;
	DWORD zero, off;
	memcpy(&zero, sym, 4); memcpy(&off, sym + 4, 4);
	if (zero != 0) snprintf(out + n, size - n, "  %.8s", sym);
	else if (off >= 4 && off < own_names.names_len) snprintf(out + n, size - n, "  %s", own_names.names + off);
}
// Return addresses found on the stack, newest first. Read through Windows, so a broken stack cannot stop it.
static int is_return(ULONG64 at)
{
	MEMORY_BASIC_INFORMATION m;
	BYTE b[7]; SIZE_T got;
	if (at < 0x10000 || !VirtualQuery((void*) (uintptr_t) at, &m, sizeof(m)) || m.Type != MEM_IMAGE || (m.Protect & 0xF0) == 0) return 0;
	if (!ReadProcessMemory(GetCurrentProcess(), (void*) (uintptr_t) (at - 7), b, 7, &got) || got != 7) return 0;
	return b[2] == 0xE8 || (b[5] == 0xFF && (b[6] & 0x38) == 0x10) || (b[4] == 0xFF && (b[5] & 0x38) == 0x10)
	       || (b[1] == 0xFF && (b[2] & 0x38) == 0x10) || (b[0] == 0xFF && (b[1] & 0x38) == 0x10);
}
static ULONG64 copied[8192];   // 64 KB
static SIZE_T copy_stack(ULONG64 sp)
{
	SIZE_T n = 0, got;
	for (sp &= ~7ull; n < sizeof(copied); n += got)   // page by page: the stack ends somewhere
	{
		SIZE_T part = 4096 - ((sp + n) & 4095);
		if (part > sizeof(copied) - n) part = sizeof(copied) - n;
		got = 0;
		if (!ReadProcessMemory(GetCurrentProcess(), (void*) (uintptr_t) (sp + n), (char*) copied + n, part, &got) || got == 0) break;
	}
	return n / 8;
}

// --- Windows' own log -------------------------------------------------------
static int windows_said(const wchar_t* from, int id, unsigned long long within_ms)
{
	static HMODULE lib;
	static EVT_HANDLE (WINAPI *query)(EVT_HANDLE, LPCWSTR, LPCWSTR, DWORD);
	static BOOL (WINAPI *next)(EVT_HANDLE, DWORD, EVT_HANDLE*, DWORD, DWORD, PDWORD);
	static BOOL (WINAPI *done)(EVT_HANDLE);
	if (lib == NULL)
	{
		lib = LoadLibraryExA("wevtapi.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
		if (lib == NULL) return -1;
		query = (void*) GetProcAddress(lib, "EvtQuery"); next = (void*) GetProcAddress(lib, "EvtNext"); done = (void*) GetProcAddress(lib, "EvtClose");
	}
	if (query == NULL || next == NULL || done == NULL) return -1;
	wchar_t q[300];
	_snwprintf(q, 300, L"*[System[Provider[@Name='%ls'] and (EventID=%d) and TimeCreated[timediff(@SystemTime) <= %llu]]]", from, id, within_ms);
	EVT_HANDLE r = query(NULL, L"System", q, EvtQueryChannelPath | EvtQueryReverseDirection), e = NULL;
	if (r == NULL) return -1;
	DWORD n = 0;
	const int found = next(r, 1, &e, 1000, 0, &n) && n == 1;
	if (e != NULL) done(e);
	done(r);
	return found;
}

// --- the report -------------------------------------------------------------
static int is_glow(const char* s) { return strstr(s, "blur") || strstr(s, "filter") || strstr(s, "color_matrix") || strstr(s, "compose") || strstr(s, "displace"); }

static void put(FILE* f, const char* form, ...)
{
	va_list a;
	va_start(a, form);
	vfprintf(f, form, a);
	va_end(a);
}

static void put_steps(FILE* f, const Shot* s)
{
	const unsigned n = s->steps < PASSES ? s->steps : PASSES;
	for (unsigned i = 0; i < n; )
	{
		unsigned k = i + 1;
		while (k < n && s->step[k] == s->step[i] && s->unsent[k] == s->unsent[i]) k++;
		put(f, "%s%s%s", i ? ", " : "      ", s->unsent[i] ? "(left out) " : "", s->step[i]);
		if (k - i > 1) put(f, " x%u", k - i);
		i = k;
	}
	if (s->steps > n) put(f, ", and %u more", s->steps - n);
	put(f, "\n");
}

// The frame the chip is stuck on goes to disk at once: after the reset the PC may not let us write anything.
static unsigned stalls;
static void look_stalled(void)
{
	if (stalls >= STALLS_MAX) return;
	const double now = ms();
	const unsigned newest = shot_at, oldest = newest >= SHOTS - 1 ? newest - (SHOTS - 1) : 0;
	for (unsigned k = oldest; k <= newest; k++)
	{
		const Shot* s = &shot[k % SHOTS];
		if (s->id != k || s->state == 0 || s->done != 0) continue;
		if (now - s->sent < STALL_MS || (stalls != 0 && k <= stall_id)) return;   // the oldest unfinished one decides
		stall_id = k; stalls++;
		FILE* f = report("crash-report.txt", "a");
		if (f == NULL) return;
		head(f, "GRAPHICS CHIP STUCK");
		put(f, "  Graphics chip: %s\n", chip);
		put(f, "  Running for %.0f s. Last click at %d,%d, %.0f s before.\n", now / 1000, click_x, click_y, click_x < 0 ? 0 : (now - click_at) / 1000);
		put(f, "  Frame %u not reported finished %.0f ms after it was sent: %u steps, glows %u painted %u left out, %llu KB, %llu corners\n",
			k, now - s->sent, s->steps, s->painted, s->left, s->kb, s->corners);
		put_steps(f, s);
		const Shot* b = &shot[(k - 1) % SHOTS];
		if (k != 0 && b->id == k - 1) { put(f, "  The frame before it (finished: %s), %u steps, %llu KB, %llu corners\n", b->done != 0 ? "yes" : "no", b->steps, b->kb, b->corners); put_steps(f, b); }
		put(f, "\n");
		fclose(f);
		InterlockedExchange(&stalled, 1);
		return;
	}
}

static void put_shared(FILE* f)
{
	put(f, "  Graphics chip: %s\n", chip);
	put(f, "  Running for %.0f s. Last click %s", ms() / 1000, click_x < 0 ? "none\n" : "");
	if (click_x >= 0) put(f, "at %d,%d, %.0f s before. Last mouse or key %.0f s before.\n", click_x, click_y, (ms() - click_at) / 1000, (ms() - input_at) / 1000);
	SYSTEM_POWER_STATUS p;
	if (GetSystemPowerStatus(&p)) put(f, "  Power: %s, battery %d%%\n", p.ACLineStatus == 1 ? "plugged in" : "on battery", p.BatteryLifePercent);
	put(f, "\n  Every 5 s, newest last (memory in MB):\n    second  game  in RAM  PC free  graphics  processor  frames  worst ms  chip worst ms  glows painted/left out\n");
	const unsigned n = samples < SAMPLES ? samples : SAMPLES;
	for (unsigned i = samples - n; i < samples; i++)
	{
		const Sample* s = &sample[i % SAMPLES];
		if (n > 32 && i > samples - n + 2 && i < samples - 28) { if (i == samples - n + 3) put(f, "    ...\n"); continue; }
		put(f, "    %6.0f %5u  %6u  %7u  %8u  %8d%%  %6d  %8d  %13d  %u/%u\n", s->at / 1000, s->own_mb, s->own_ram_mb, s->free_mb, s->chip_mb, s->cpu, s->frames, s->worst, s->chip_worst, s->painted, s->left);
	}
	if (slows != 0) put(f, "\n  Last slow moments:\n");
	for (unsigned i = slows > 8 ? slows - 8 : 0; i < slows; i++) put(f, "    %s\n", slow[i % 8]);

}

static unsigned free_mb(void)
{
	MEMORYSTATUSEX m = { sizeof(m) };
	return GlobalMemoryStatusEx(&m) ? (unsigned) ((m.ullAvailPageFile < m.ullAvailPhys ? m.ullAvailPageFile : m.ullAvailPhys) >> 20) : 0;
}

static void head(FILE* f, const char* title)
{
	SYSTEMTIME t;
	GetLocalTime(&t);
	const IMAGE_DOS_HEADER* d = (const void*) GetModuleHandleA(NULL);
	const IMAGE_NT_HEADERS* n = (const void*) ((const char*) d + d->e_lfanew);
	put(f, "==== %04u-%02u-%02u %02u:%02u:%02u  %s ====\n", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, title);
	put(f, "  Build %08lX\n", n->FileHeader.TimeDateStamp);
}

static void take_sample(IDXGIAdapter3* adapter);
static IDXGIAdapter3* chip_memory;
static void write_report(void)
{
	take_sample(chip_memory);   // how things stood at the end

	const double now = ms();
	char where[400] = "";
	if (own_names.syms == NULL) read_names();
	if (what.kind == K_CRASH && what.ip != 0) place(what.ip, where, sizeof(where));

	// Windows writes its line up to a few seconds after the reset. Not for a freeze: that is still going on.
	int reset = 0;
	for (int i = 0; i < (what.kind == K_CHIP ? 26 : 4) && (reset = windows_said(L"Display", 4101, 20000)) == 0; i++) Sleep(500);
	const unsigned room = free_mb();

	// frames sent that the chip had not finished in time
	const unsigned newest = shot_at, oldest = newest >= SHOTS - 1 ? newest - (SHOTS - 1) : 0;
	int open = 0, glows = 0, others = 0;
	for (unsigned k = oldest; k <= newest; k++)
	{
		const Shot* s = &shot[k % SHOTS];
		if (s->id != k || s->state == 0 || (s->done != 0 && s->done - s->sent < LATE_MS)) continue;
		open++;
		for (unsigned i = 0; i < s->steps && i < PASSES; i++)
			if (!s->unsent[i]) { if (is_glow(s->step[i])) glows++; else others++; }
	}
	const char* title = what.kind == K_FREEZE ? (reset > 0 ? "FROZEN, GRAPHICS DRIVER STOPPED" : "FROZEN")
		: reset > 0 ? "GRAPHICS DRIVER STOPPED" : room < 300 ? "MEMORY RAN OUT"
		: what.kind == K_CHIP ? "GRAPHICS LIBRARY STOPPED, NO DRIVER RESET SEEN YET" : "THE GAME'S OWN CODE CRASHED";

	FILE* f = report("crash-report.txt", "a");
	if (f == NULL) return;
	head(f, title);
	put(f, "  Noticed by: %s\n", what.cause);
	put(f, "  Windows says the graphics driver was reset: %s\n", reset > 0 ? "yes" : reset == 0 ? "not yet (it can note one up to 11 s later: System log, Display 4101)" : "could not ask");
	if (reset > 0 && strstr(chip, "Intel") != NULL && strstr(chip, "(Vulkan)") != NULL)
		put(f, "  The Intel shop freeze? YES, by its signs (Intel chip, Vulkan, driver reset). Frames it was seen stuck on: %u\n", stalls);
	else if (reset > 0 && open != 0)
		put(f, "  Same kind as the shop crash of Dec 29 1:29 AM? %s\n", glows != 0
			? "MAYBE: glow or blur work was in the unfinished frames" : "NO: no glow or blur work was in the unfinished frames");
	else if (reset > 0) put(f, "  Same kind as the shop crash of Dec 29 1:29 AM? UNKNOWN: every frame sent was finished\n");
	else if (reset == 0 && what.kind == K_CHIP)
		put(f, "  Same kind as the shop crash of Dec 29 2:03 AM (it crawled, then the graphics were lost)? POSSIBLY: no driver reset seen yet\n");
	else if (reset == 0 && what.kind == K_CRASH) put(f, "  Same kind as the shop crashes of Dec 29? NO: both of those were in the graphics\n");
	put(f, "  Unfinished frames: %d, with %d glow or blur steps and %d other steps\n", open, glows, others);
	put(f, "  Free memory on the PC: %u MB\n", room);
	if (what.has_error)
		put(f, "  Error %08lX at %s%s%llx\n", what.error.ExceptionCode, where,
			what.error.ExceptionCode == EXCEPTION_ACCESS_VIOLATION && what.error.NumberParameters > 1
				? (what.error.ExceptionInformation[0] == 1 ? ", writing to " : ", reading from ") : ", detail ",
			what.error.NumberParameters > 1 ? (unsigned long long) what.error.ExceptionInformation[1] : 0ull);
	fflush(f);

	put(f, "\n  Last frames sent to the graphics chip, newest last:\n");
	for (unsigned k = oldest; k <= newest; k++)
	{
		const Shot* s = &shot[k % SHOTS];
		if (s->id != k || (s->state == 0 && s->steps == 0)) continue;
		put(f, "    frame %u, ", k);
		if (s->state == 0) put(f, "not sent yet");
		else
		{
			put(f, "%.0f ms before, ", now - s->sent);
			if (s->state == 1) put(f, "STILL BEING SENT");
			else if (s->done == 0) put(f, "NOT FINISHED");
			else put(f, "%s after %.0f ms", s->done - s->sent < LATE_MS ? "finished" : "let go", s->done - s->sent);
		}
		put(f, ", %u steps, glows %u painted %u left out, %llu KB, %llu corners\n", s->steps, s->painted, s->left, s->kb, s->corners);
		if (k + 3 > newest || (s->state != 0 && s->done == 0)) put_steps(f, s);
	}
	if (what.sp != 0)
	{
		put(f, "\n  Where the program was, innermost first (likely calls):\n");
		if (what.kind != K_FREEZE) copied[0] = 0;
		static SIZE_T n;
		n = what.kind == K_FREEZE ? sizeof(copied) / 8 : copy_stack(what.sp);
		place(what.ip, where, sizeof(where));
		put(f, "    %s\n", where);
		int shown = 0;
		for (SIZE_T i = 0; i < n && shown < 30; i++)
			if (copied[i] != 0 && is_return(copied[i])) { place(copied[i] - 1, where, sizeof(where)); put(f, "    %s\n", where); shown++; }
	}
	put(f, "\n");
	put_shared(f);
	put(f, "\n");
	fclose(f);
}

static void forget_run(void) { InterlockedExchange(&closing, 1); if (on) DeleteFileA(beside("running.txt")); }
void win_crash_closing(void) { forget_run(); }

// Called on whichever thread met the trouble; the writing is done by another, with a stack that is whole.
// Returns when the report is written. The first trouble counts: what follows is usually its doing.
void win_crash_report(const char* cause, int graphics, EXCEPTION_POINTERS* p)
{
	if (!on || closing) return;
	if (InterlockedExchange(&reported, 1)) { WaitForSingleObject(finished, 20000); return; }
	what.cause = cause;
	what.kind = graphics ? K_CHIP : K_CRASH;
	what.has_error = p != NULL;
	if (p != NULL) { what.error = *p->ExceptionRecord; what.ip = p->ContextRecord->Rip; what.sp = p->ContextRecord->Rsp; }
	else
	{
		CONTEXT c;
		RtlCaptureContext(&c);
		what.ip = c.Rip; what.sp = c.Rsp;
	}
	SetEvent(wake);
	WaitForSingleObject(finished, 20000);
	forget_run();
}

static void on_abort(int unused)
{
	(void) unused;
	win_crash_report("the program gave up (abort)", 0, NULL);
	TerminateProcess(GetCurrentProcess(), 3);
}

static BOOL WINAPI on_console(DWORD kind) { (void) kind; forget_run(); return FALSE; }   // its window was closed

// --- the watcher ------------------------------------------------------------
static IDXGIAdapter3* find_chip(void)
{
	static const GUID factory_id = { 0x770aae78, 0xf26f, 0x4dba, { 0xa8, 0x29, 0x25, 0x3c, 0x83, 0xd1, 0xb3, 0x87 } };
	static const GUID adapter_id = { 0x645967a4, 0x1392, 0x4310, { 0xa7, 0x98, 0x80, 0x53, 0xce, 0x3e, 0x93, 0xfd } };
	HMODULE lib = LoadLibraryExA("dxgi.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	HRESULT (WINAPI *make)(const GUID*, void**) = lib != NULL ? (void*) GetProcAddress(lib, "CreateDXGIFactory1") : NULL;
	IDXGIFactory1* f = NULL; IDXGIAdapter1* a = NULL; IDXGIAdapter3* got = NULL;
	if (make == NULL || make(&factory_id, (void**) &f) != S_OK) return NULL;
	if (IDXGIFactory1_EnumAdapters1(f, 0, &a) == S_OK) { IDXGIAdapter1_QueryInterface(a, &adapter_id, (void**) &got); IDXGIAdapter1_Release(a); }
	IDXGIFactory1_Release(f);
	return got;
}

static int processor_busy(void)   // the whole PC, since the last call
{
	static ULONGLONG was_idle, was_all;
	FILETIME i, k, u;
	if (!GetSystemTimes(&i, &k, &u)) return 0;
#define WHOLE(t) (((ULONGLONG) t.dwHighDateTime << 32) | t.dwLowDateTime)
	const ULONGLONG idle = WHOLE(i), all = WHOLE(k) + WHOLE(u);
	const int busy = all > was_all ? (int) (100 - (idle - was_idle) * 100 / (all - was_all)) : 0;
	was_idle = idle; was_all = all;
	return busy;
}

static void take_sample(IDXGIAdapter3* adapter)
{
	static LONG was_frames; static unsigned was_painted, was_left;
	Sample s = { ms() };
	PROCESS_MEMORY_COUNTERS_EX m = { sizeof(m) };
	if (K32GetProcessMemoryInfo(GetCurrentProcess(), (void*) &m, sizeof(m))) { s.own_mb = (unsigned) (m.PrivateUsage >> 20); s.own_ram_mb = (unsigned) (m.WorkingSetSize >> 20); }
	s.free_mb = free_mb();
	DXGI_QUERY_VIDEO_MEMORY_INFO v;
	if (adapter != NULL && IDXGIAdapter3_QueryVideoMemoryInfo(adapter, 0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &v) == S_OK) s.chip_mb = (unsigned) (v.CurrentUsage >> 20);
	s.cpu = processor_busy();
	s.frames = frames - was_frames; was_frames = frames;
	s.worst = InterlockedExchange(&worst_ms, 0);
	s.chip_worst = InterlockedExchange(&chip_worst_ms, 0);
	s.painted = win_keep_painted - was_painted; was_painted = win_keep_painted;
	s.left = win_keep_left - was_left; was_left = win_keep_left;
	sample[samples % SAMPLES] = s;
	samples++;
	if (closing || getenv("BBR_REMOTE")) return;   // test runs are killed on purpose: nothing vanished
	FILE* f = report("running.txt", "w");   // still here at the next start = the game vanished
	if (f == NULL) return;
	fprintf(f, "%lu %llu\n%.0f s after its start: game memory %u MB, PC free %u MB, graphics memory %u MB, processor %d%%, %d frames in 5 s, last click %d,%d\n",
	        GetCurrentProcessId(), (unsigned long long) time(NULL), s.at / 1000, s.own_mb, s.free_mb, s.chip_mb, s.cpu, s.frames, click_x, click_y);
	fclose(f);
	if (closing) DeleteFileA(beside("running.txt"));
}

static void look_frozen(void)   // the main thread, held only while its stack is copied
{
	CONTEXT c;
	memset(&c, 0, sizeof(c));
	c.ContextFlags = CONTEXT_CONTROL;
	memset(copied, 0, sizeof(copied));
	if (SuspendThread(main_thread) == (DWORD) -1) return;
	if (GetThreadContext(main_thread, &c)) copy_stack(c.Rsp);
	ResumeThread(main_thread);
	what.ip = c.Rip; what.sp = c.Rsp;
}

static DWORD WINAPI watch(void* unused)
{
	(void) unused;
	LONG seen = 0; int still = 0, frozen = 0, part = 0;
	processor_busy();
	for (unsigned tick = 1; ; tick++)
	{
		if (WaitForSingleObject(wake, TICK_MS) == WAIT_OBJECT_0) { write_report(); SetEvent(finished); return 0; }
		if (closing) { tick--; continue; }
		if (frames != 0 && !reported) look_stalled();
		if (++part < 1000 / TICK_MS) { tick--; continue; }   // the rest once a second
		part = 0;
		if (tick == 5) chip_memory = find_chip();   // the game has its own by now
		if (tick % 5 == 0) take_sample(chip_memory);
		GUITHREADINFO g = { sizeof(g) };
		const int held = GetGUIThreadInfo(main_id, &g) && (g.flags & (GUI_INMOVESIZE | GUI_INMENUMODE | GUI_SYSTEMMENUMODE | GUI_POPUPMENUMODE));
		const LONG n = frames;
		if (n == 0 || held) { seen = n; still = 0; continue; }   // loading, or its window is being dragged
		if (n != seen)
		{
			if (still >= FREEZE_S && frozen)
			{
				FILE* f = report("crash-report.txt", "a");
				if (f != NULL) { put(f, "  (It came back by itself after about %d s.)\n\n", still); fclose(f); }
			}
			seen = n; still = 0;
			continue;
		}
		if (++still == FREEZE_S && !reported && ++frozen <= 3)
		{
			look_frozen();
			what.cause = "no new picture for 10 s"; what.kind = K_FREEZE; what.has_error = 0;
			write_report();
		}
	}
}

static void look_back(void)   // did the last run end without a word?
{
	FILE* f = report("running.txt", "r");
	if (f == NULL) return;
	unsigned long pid = 0; unsigned long long then = 0; char line[80];
	const int ok = fgets(line, sizeof(line), f) && sscanf(line, "%9lu %18llu", &pid, &then) == 2 && then <= (unsigned long long) time(NULL);
	fclose(f);
	HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
	if (p != NULL)
	{
		char path[MAX_PATH]; DWORD n = MAX_PATH, code = 0;
		const int alive = GetExitCodeProcess(p, &code) && code == STILL_ACTIVE && QueryFullProcessImageNameA(p, 0, path, &n) && strstr(path, "BurritoBison") != NULL;
		CloseHandle(p);
		if (alive) return;   // two games at once
	}
	DeleteFileA(beside("running.txt"));
	if (!ok) return;
	const unsigned long long ago = ((unsigned long long) time(NULL) - then) * 1000 + 15000;
	const int reset = windows_said(L"Display", 4101, ago), power = windows_said(L"Microsoft-Windows-Kernel-Power", 41, ago);
	f = report("crash-report.txt", "a");
	if (f == NULL) return;
	head(f, power > 0 ? "LAST TIME THE PC WENT DOWN" : reset > 0 ? "LAST TIME THE GAME VANISHED, GRAPHICS DRIVER STOPPED" : "LAST TIME THE GAME VANISHED");
	put(f, "  It ended without closing and without a crash report: closed by force, or stopped too hard to write one.\n");
	put(f, "  Since then Windows logged a graphics driver reset: %s; the PC going down: %s\n", reset > 0 ? "yes" : "no", power > 0 ? "yes" : "no");
	fclose(f);
}

__attribute__((constructor)) static void win_crash_start(void)
{
	LARGE_INTEGER q;
	QueryPerformanceFrequency(&q);
	t_unit = 1000.0 / q.QuadPart;
	t_zero = ms();
	if (getenv("BBR_CRASHLOG") == NULL && (getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP") || getenv("BBR_NORECOVER"))) return;
	DWORD n = GetModuleFileNameA(NULL, folder, MAX_PATH);
	if (!n || n >= MAX_PATH) return;
	while (n > 0 && folder[n - 1] != '\\') n--;
	folder[n] = 0;
	wake = CreateEventA(NULL, TRUE, FALSE, NULL);
	finished = CreateEventA(NULL, TRUE, FALSE, NULL);
	main_id = GetCurrentThreadId();
	DuplicateHandle(GetCurrentProcess(), GetCurrentThread(), GetCurrentProcess(), &main_thread, 0, FALSE, DUPLICATE_SAME_ACCESS);
	if (wake == NULL || finished == NULL || main_thread == NULL) return;
	HANDLE t = CreateThread(NULL, 0, watch, NULL, 0, NULL);
	if (t == NULL) return;
	SetThreadPriority(t, THREAD_PRIORITY_ABOVE_NORMAL);
	CloseHandle(t);
	on = 1;
	ULONG room = 65536;   // so that a full stack can still be reported
	SetThreadStackGuarantee(&room);
	look_back();
	signal(SIGABRT, on_abort);
	SetConsoleCtrlHandler(on_console, TRUE);
	atexit(forget_run);
}
