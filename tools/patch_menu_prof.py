"""A sampling profiler for the game thread, on only with BBR_PROF=1.

The build: patch_win.py calls apply(OUT), which adds bbr_prof.c to the program. Run with BBR_PROF=1
and it writes prof.txt beside the program: about 1000 lines a second, "ms address caller module".
Reading it (seconds from the program's start; no ranges = every 5 s):

    python -I tools/patch_menu_prof.py build/win/app/prof.txt 12,20 25,33
"""
import bisect, collections, pathlib, struct, sys

C = r'''#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static HANDLE game;
static ULONG_PTR image, code, code_end, stack_top;

static int is_return(ULONG_PTR at)
{
	if (at < code + 6 || at >= code_end) return 0;
	const unsigned char* b = (const unsigned char*) at;
	return b[-5] == 0xE8 || (b[-6] == 0xFF && b[-5] == 0x15) || (b[-2] == 0xFF && (b[-1] & 0xF8) == 0xD0);
}

static DWORD WINAPI sample(void* unused)
{
	char path[MAX_PATH];
	DWORD length = GetModuleFileNameA(NULL, path, MAX_PATH);
	if (!length || length >= MAX_PATH - 9) return 0;
	char* end = strrchr(path, '\\');
	if (end == NULL) return 0;
	snprintf(end + 1, path + MAX_PATH - end - 1, "prof.txt");
	extern FILE* win_profile_open(const char* path);
	FILE* f = win_profile_open(path);
	if (f == NULL) return 0;
	HANDLE timer = CreateWaitableTimerExW(NULL, NULL, 2 /* high resolution */, TIMER_ALL_ACCESS);
	const ULONGLONG start = GetTickCount64();
	ULONGLONG flushed = start;
	for (;;)
	{
		LARGE_INTEGER due = { .QuadPart = -10000 };   // 1 ms
		if (timer != NULL && SetWaitableTimer(timer, &due, 0, NULL, NULL, FALSE)) WaitForSingleObject(timer, INFINITE);
		else Sleep(1);
		CONTEXT c;
		c.ContextFlags = CONTEXT_CONTROL;
		if (SuspendThread(game) == (DWORD) -1) break;
		ULONG_PTR at = 0, caller = 0;
		if (GetThreadContext(game, &c))
		{
			at = c.Rip;
			// Nothing here may take a lock: the game thread may hold it. Plain reads of its stack.
			const ULONG_PTR* s = (const ULONG_PTR*) ((c.Rsp + 7) & ~(ULONG_PTR) 7);
			for (int i = 0; i < 2048 && (ULONG_PTR) (s + i + 1) <= stack_top; i++)
				if (is_return(s[i])) { caller = s[i]; break; }
		}
		ResumeThread(game);
		if (at == 0) continue;
		const char* module = "exe";
		char other[MAX_PATH];
		if (at < code || at >= code_end)
		{
			HMODULE m;
			module = "?";
			if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCSTR) at, &m)
			    && GetModuleFileNameA(m, other, MAX_PATH))
				module = strrchr(other, '\\') != NULL ? strrchr(other, '\\') + 1 : other;
		}
		const ULONGLONG now = GetTickCount64();
		fprintf(f, "%llu %llx %llx %s\n", (unsigned long long) (now - start), (unsigned long long) (at - image),
		        (unsigned long long) (caller != 0 ? caller - image : 0), module);
		if (now - flushed >= 1000) { fflush(f); flushed = now; }
	}
	fclose(f);
	return 0;
}

__attribute__((constructor)) static void bbr_prof_start(void)   // on the thread that runs main
{
	const char* on = getenv("BBR_PROF");
	if (on == NULL || on[0] == '0') return;
	image = (ULONG_PTR) GetModuleHandleA(NULL);
	const IMAGE_NT_HEADERS64* n = (const IMAGE_NT_HEADERS64*) (image + ((const IMAGE_DOS_HEADER*) image)->e_lfanew);
	code = image + n->OptionalHeader.BaseOfCode;
	code_end = code + n->OptionalHeader.SizeOfCode;
	ULONG_PTR low;
	GetCurrentThreadStackLimits(&low, &stack_top);
	if (!DuplicateHandle(GetCurrentProcess(), GetCurrentThread(), GetCurrentProcess(), &game, 0, FALSE, DUPLICATE_SAME_ACCESS)) return;
	HANDLE t = CreateThread(NULL, 0, sample, NULL, 0, NULL);
	if (t == NULL) return;
	SetThreadPriority(t, THREAD_PRIORITY_TIME_CRITICAL);
	CloseHandle(t);
}
'''


def apply(out):
    o = pathlib.Path(out) / "bbr_prof.c"
    text = C
    if not o.exists() or o.read_text(encoding="utf-8") != text:
        o.write_text(text, encoding="utf-8", newline="\n")


def names(exe):
    """Function addresses (from the image base) and names, from the program's own symbol table."""
    d = pathlib.Path(exe).read_bytes()
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    nsec, _, symoff, nsym, optsize = struct.unpack_from("<HIIIH", d, pe + 6)
    base = [struct.unpack_from("<I", d, pe + 24 + optsize + 40 * i + 12)[0] for i in range(nsec)]
    strings = symoff + 18 * nsym
    found, i = [], 0
    while i < nsym:
        s = symoff + 18 * i
        value, sec, kind = struct.unpack_from("<IhH", d, s + 8)
        if 0 < sec <= nsec and kind == 0x20:
            if d[s:s + 4] == b"\0\0\0\0":
                at = strings + struct.unpack_from("<I", d, s + 4)[0]
                name = d[at:d.index(b"\0", at)]
            else:
                name = d[s:s + 8].rstrip(b"\0")
            found.append((base[sec - 1] + value, name.decode("ascii", "replace")))
        i += 1 + d[s + 17]
    found.sort()
    return [a for a, _ in found], [n for _, n in found]


def report(log, ranges, exe=None):
    addr, name = names(exe or pathlib.Path(log).parent / "BurritoBisonRevenge.exe")

    def fn(a):
        i = bisect.bisect_right(addr, a) - 1
        return name[i] if i >= 0 else "?"

    rows = []
    for line in open(log, encoding="utf-8", errors="replace"):
        p = line.split(None, 3)
        if len(p) == 4:
            rows.append((int(p[0]) / 1000, int(p[1], 16), int(p[2], 16), p[3].strip()))
    if not ranges:
        ranges = [(t, t + 5) for t in range(0, int(rows[-1][0]) + 1, 5)] if rows else []
    for a, b in ranges:
        sel = [r for r in rows if a <= r[0] < b]
        if not sel:
            continue
        tally = collections.Counter(fn(r[1]) if r[3] == "exe" else f"{r[3]} <- {fn(r[2])}" for r in sel)
        print(f"== {a}-{b} s: {len(sel)} samples")
        for what, n in tally.most_common(30):
            print(f"{100 * n / len(sel):5.1f}%  {what}")


if __name__ == "__main__":
    report(sys.argv[1], [tuple(float(x) for x in r.split(",")) for r in sys.argv[2:]])
