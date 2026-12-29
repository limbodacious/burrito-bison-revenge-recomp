// bbr_jobs: runs f(arg, 0) .. f(arg, n - 1) on all processor threads and returns when all are done.
// The caller works too. One caller at a time (the game's thread); f must not call bbr_jobs.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>

static struct
{
	SRWLOCK lock; CONDITION_VARIABLE go, done;
	void (*f)(void*, int); void* arg;
	volatile LONG next; int n;
	int threads, busy; unsigned round;
} J = { SRWLOCK_INIT, CONDITION_VARIABLE_INIT, CONDITION_VARIABLE_INIT };

static void work(void (*f)(void*, int), void* arg, int n)
{
	for (int i; (i = (int) InterlockedIncrement(&J.next) - 1) < n; ) f(arg, i);
}

static DWORD WINAPI worker(void* p)
{
	unsigned seen = 0;
	(void) p;
	AcquireSRWLockExclusive(&J.lock);
	for (;;)
	{
		while (J.round == seen) SleepConditionVariableSRW(&J.go, &J.lock, INFINITE, 0);
		seen = J.round;
		void (*f)(void*, int) = J.f; void* arg = J.arg; const int n = J.n;
		ReleaseSRWLockExclusive(&J.lock);
		work(f, arg, n);
		AcquireSRWLockExclusive(&J.lock);
		if (--J.busy == 0) WakeConditionVariable(&J.done);
	}
}

void bbr_jobs(int n, void (*f)(void*, int), void* arg)
{
	if (n < 2) { if (n == 1) f(arg, 0); return; }
	static int started = 0;
	if (!started)
	{
		started = 1;
		SYSTEM_INFO si; GetSystemInfo(&si);
		const char* e = getenv("BBR_THREADS");
		int want = (e != NULL && atoi(e) > 0 ? atoi(e) : (int) si.dwNumberOfProcessors) - 1;
		if (want > 15) want = 15;
		for (int i = 0; i < want; i++)
		{
			HANDLE h = CreateThread(NULL, 256 * 1024, worker, NULL, 0, NULL);
			if (h == NULL) break;
			CloseHandle(h);
			J.threads++;
		}
	}
	if (J.threads == 0) { for (int i = 0; i < n; i++) f(arg, i); return; }
	AcquireSRWLockExclusive(&J.lock);
	J.f = f; J.arg = arg; J.n = n; J.next = 0;
	J.busy = J.threads; J.round++;
	ReleaseSRWLockExclusive(&J.lock);
	WakeAllConditionVariable(&J.go);
	work(f, arg, n);
	AcquireSRWLockExclusive(&J.lock);
	while (J.busy != 0) SleepConditionVariableSRW(&J.done, &J.lock, INFINITE, 0);
	ReleaseSRWLockExclusive(&J.lock);
}
