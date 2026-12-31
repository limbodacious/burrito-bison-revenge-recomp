// When Windows resets the graphics driver, wgpu-native cannot carry on: the next call with the lost device
// panics, and the panic ends the program. The device and what was made with it are not rebuilt here. The game
// starts itself again and notes it in graphics-resets.log. It comes back on OpenGL, and a small file beside the
// program makes later starts use OpenGL too (win_settings.c reads it). A reset on OpenGL itself: the restart
// waits for each frame (BBR_WAIT=1).
// How a reset is noticed, whichever comes first: wgpu's device lost or error callback, DirectX 12's "device
// removed" answer (asked once a frame), or the panic itself (it is raised as an exception before it ends us).
// BBR_NORECOVER=1 turns restarting off, as does a test run. BBR_FAKE_RESET=<frames> acts a reset out.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "win_files.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <webgpu/webgpu.h>
#include <d3d12.h>

#define RUST_PANIC 0x20474343u   // wgpu_native.dll is built with the GNU tools: a panic is raised with this code
#define WINDOW_S 300             // at most RESTARTS_MAX restarts in this many seconds
#define RESTARTS_MAX 2

extern int win_is_loading(void);
extern void win_crash_report(const char* cause, int graphics, EXCEPTION_POINTERS* p);   // win_crash.c
extern void win_crash_step(const char* label), win_crash_chip(const char* name), win_crash_closing(void);

static volatile LONG going, quitting;
static char adapter_name[128] = "unknown";
static const char* volatile last_pass = "none";
static int dx12, opengl;
static ID3D12Device* devices[4];
static ULONGLONG started;
static LPTOP_LEVEL_EXCEPTION_FILTER earlier_filter;

static unsigned long long now_s(void)
{
	FILETIME f;
	GetSystemTimeAsFileTime(&f);
	return (((unsigned long long) f.dwHighDateTime << 32) | f.dwLowDateTime) / 10000000ull;
}

static int testing(void)
{
	return getenv("BBR_NORECOVER") || getenv("BBR_REMOTE") || getenv("BBR_STEP") || getenv("BBR_PLAY");
}

extern unsigned win_keep_painted, win_keep_left;   // win_platform.c
extern int win_logs(void);   // win_settings.c
static void note(const char* cause, const char* did)
{
	if (!win_logs()) return;
	char path[MAX_PATH + 32];
	DWORD n = GetModuleFileNameA(NULL, path, MAX_PATH);
	if (!n || n >= MAX_PATH) return;
	while (n > 0 && path[n - 1] != '\\') n--;
	strcpy(path + n, "graphics-resets.log");
	SYSTEMTIME t;
	GetLocalTime(&t);
	char line[512];
	const int len = snprintf(line, sizeof(line), "%04u-%02u-%02u %02u:%02u:%02u | %s | %s | adapter %s | last pass encoded %s | %llu s after start | glow layers painted %u, left out %u | %s\r\n",
		t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, cause, win_is_loading() ? "loading" : "playing",
		adapter_name, last_pass, (GetTickCount64() - started) / 1000, win_keep_painted, win_keep_left, did);
	if (len <= 0) return;
	const DWORD size = len < (int) sizeof(line) ? (DWORD) len : (DWORD) sizeof(line) - 1;
	FILE* f = bbr_open_a(path, "ab");
	if (f == NULL) return;
	fwrite(line, 1, size, f);
	fclose(f);
}

static void remember_opengl(void)
{
	wchar_t path[MAX_PATH + 32];
	DWORD n = GetModuleFileNameW(NULL, path, MAX_PATH);
	if (!n || n >= MAX_PATH) return;
	while (n > 0 && path[n - 1] != L'\\') n--;
	wcscpy(path + n, L"opengl-after-freeze.txt");
	FILE* f = bbr_open(path, "wb");
	if (f == NULL) return;
	fputs("The graphics froze on this PC, so the game draws with OpenGL while settings.ini says renderer = auto.\r\n"
	      "Delete this file to go back.\r\n", f);
	fclose(f);
}

static void say(const wchar_t* text)
{
	MessageBoxW(NULL, text, L"Burrito Bison Revenge", MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST);
}

static int start_again(void)
{
	static wchar_t exe[MAX_PATH], cmd[32768];
	DWORD n = GetModuleFileNameW(NULL, exe, MAX_PATH);
	if (n == 0 || n >= MAX_PATH) return 0;
	lstrcpynW(cmd, GetCommandLineW(), 32768);
	STARTUPINFOW si = { sizeof(si) };
	PROCESS_INFORMATION pi;
	if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) return 0;
	AllowSetForegroundWindow(pi.dwProcessId);
	CloseHandle(pi.hThread);
	CloseHandle(pi.hProcess);
	return 1;
}

// The graphics are gone. Does not return, except in a test run or while quitting.
static void reset_seen(const char* cause)
{
	if (quitting) return;
	if (testing())
	{
		static volatile LONG told;
		if (!InterlockedExchange(&told, 1))
		{
			win_crash_report(cause, 1, NULL);   // writes only with BBR_CRASHLOG=1
			note(cause, "not restarted (test run)");
		}
		return;
	}
	if (InterlockedExchange(&going, 1)) Sleep(INFINITE);   // another thread is restarting; this one must not end us first
	win_crash_report(cause, 1, NULL);

	// BBR_RESET: when the earlier restarts of this chain were, "<one before> <last>"
	unsigned long long a = 0, b = 0;
	const char* e = getenv("BBR_RESET");
	if (e != NULL) sscanf(e, "%llu %llu", &a, &b);
	const unsigned long long t = now_s();
	const int recent = (a != 0 && t - a < WINDOW_S) + (b != 0 && t - b < WINDOW_S);
	if (recent >= RESTARTS_MAX)
	{
		note(cause, "gave up");
		SetEnvironmentVariableA("BBR_GIVEUP", "1");
	}
	else
	{
		char times[64];
		snprintf(times, sizeof(times), "%llu %llu", b, t);
		SetEnvironmentVariableA("BBR_RESET", times);
		if (opengl) SetEnvironmentVariableA("BBR_WAIT", "1");   // the gentler way: each frame is finished before the next
		else { SetEnvironmentVariableA("BBR_GPU", "gl"); remember_opengl(); }
		SetEnvironmentVariableA("BBR_FAKE_RESET", NULL);
		note(cause, opengl ? "restarting" : "restarting on OpenGL");
	}
	fflush(NULL);
	if (!start_again())
		say(L"The graphics stopped and the game could not restart itself.\n\nYour saved progress is kept. Please start the game again.");
	TerminateProcess(GetCurrentProcess(), 3);
}

static LONG CALLBACK on_panic(EXCEPTION_POINTERS* p)
{
	if (p->ExceptionRecord->ExceptionCode == RUST_PANIC) reset_seen("graphics library panic");
	return EXCEPTION_CONTINUE_SEARCH;
}

static int removed(void)
{
	if (!dx12) return 0;
	for (int i = 0; i < 4; i++)
		if (devices[i] != NULL && devices[i]->lpVtbl->GetDeviceRemovedReason(devices[i]) != S_OK) return 1;
	return 0;
}

// a crash inside a driver that has just been reset
static LONG WINAPI on_crash(EXCEPTION_POINTERS* p)
{
	if (quitting) return EXCEPTION_CONTINUE_SEARCH;
	const int gone = removed();
	win_crash_report(gone ? "crash after device removed" : "a crash", gone, p);
	if (gone) reset_seen("crash after device removed");
	if (!testing()) say(win_logs() ? L"The game ran into an error and has to close.\n\nYour saved progress is kept. What happened is in crash-report.txt."
		: L"The game ran into an error and has to close.\n\nYour saved progress is kept.");
	return earlier_filter != NULL ? earlier_filter(p) : EXCEPTION_CONTINUE_SEARCH;
}

// --- called from the renderer (tools/patch_recover.py) and win_platform.c ----
void win_recover_quit(void) { InterlockedExchange(&quitting, 1); win_crash_closing(); }

void win_recover_d3d(void* device)   // every DirectX 12 device wgpu makes
{
	for (int i = 0; i < 4; i++)
	{
		if (devices[i] == device) return;
		if (devices[i] == NULL)
		{
			devices[i] = device;
			devices[i]->lpVtbl->AddRef(devices[i]);
			return;
		}
	}
}

void win_recover_adapter(WGPUAdapter adapter)
{
	WGPUAdapterInfo i = {0};
	wgpuAdapterGetInfo(adapter, &i);
	dx12 = i.backendType == WGPUBackendType_D3D12;
	opengl = i.backendType == WGPUBackendType_OpenGL;
	snprintf(adapter_name, sizeof(adapter_name), "%.*s (%s)", (int) i.device.length, i.device.data ? i.device.data : "",
		dx12 ? "DirectX 12" : i.backendType == WGPUBackendType_Vulkan ? "Vulkan" : i.backendType == WGPUBackendType_OpenGL ? "OpenGL" : "other");
	char full[160];
	snprintf(full, sizeof(full), "%s, driver %.*s", adapter_name, (int) i.description.length, i.description.data ? i.description.data : "");
	win_crash_chip(full);
	wgpuAdapterInfoFreeMembers(i);
	for (int k = 0; !dx12 && k < 4; k++)   // DirectX 12 is not in use: keep no device of its
		if (devices[k] != NULL) { devices[k]->lpVtbl->Release(devices[k]); devices[k] = NULL; }
}

void win_recover_pass(const char* label) { last_pass = label != NULL ? label : "unnamed"; win_crash_step(last_pass); }   // labels are fixed strings

void win_recover_lost(const WGPUDevice* device, WGPUDeviceLostReason reason, WGPUStringView message, void* u1, void* u2)
{
	(void) device; (void) u1; (void) u2;
	if (reason != WGPUDeviceLostReason_Unknown) return;   // destroyed or never made: not a reset
	fprintf(stderr, "[recover] device lost: %.*s\n", (int) message.length, message.data ? message.data : "");
	reset_seen("device lost");
}

void win_recover_error(const char* text, size_t length)
{
	static const char* const signs[] = { "device is lost", "device lost", "device was lost", "device removed" };
	char low[512];
	size_t n = 0;
	for (; text != NULL && n < length && n < sizeof(low) - 1 && text[n] != 0; n++)
		low[n] = text[n] >= 'A' && text[n] <= 'Z' ? (char) (text[n] + 32) : text[n];
	low[n] = 0;
	for (int i = 0; i < 4; i++)
		if (strstr(low, signs[i]) != NULL)
		{
			fprintf(stderr, "[recover] %.*s\n", (int) n, text);
			reset_seen("device lost error");
		}
}

void win_recover_frame(void)
{
	static int frames, fake = -1;
	if (fake < 0) { const char* e = getenv("BBR_FAKE_RESET"); fake = e != NULL ? atoi(e) : 0; }
	if (fake > 0 && ++frames == fake) RaiseException(RUST_PANIC, 0, 0, NULL);
	if (removed()) reset_seen("device removed");
}

__attribute__((constructor)) static void win_recover_start(void)
{
	started = GetTickCount64();
	if (getenv("BBR_GIVEUP") != NULL)   // the third reset in a few minutes: only say so
	{
		say(L"The graphics stopped a third time within 5 minutes, so the game did not restart again.\n\n"
		    L"Your saved progress is kept. Restart the PC, then start the game.");
		ExitProcess(1);
	}
	AddVectoredExceptionHandler(1, on_panic);
	earlier_filter = SetUnhandledExceptionFilter(on_crash);
}

static DWORD WINAPI restarted_notice(void* p)
{
	(void) p;
	say(win_logs() ? L"The graphics stopped (usually Windows resetting the graphics driver), so the game restarted itself.\n\n"
	    L"Your saved progress is kept. The run you were in is lost. What happened is in crash-report.txt."
	    : L"The graphics stopped (usually Windows resetting the graphics driver), so the game restarted itself.\n\n"
	    L"Your saved progress is kept. The run you were in is lost.");
	return 0;
}

// after a restart: give the driver a moment to come back, and say what happened while the game loads
__attribute__((constructor)) static void win_recover_restarted(void)
{
	if (getenv("BBR_RESET") == NULL || getenv("BBR_GIVEUP") != NULL) return;
	Sleep(2000);
	HANDLE t = CreateThread(NULL, 0, restarted_notice, NULL, 0, NULL);
	if (t != NULL) CloseHandle(t);
}
