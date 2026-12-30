// Interrupts the graphics chip on purpose: a tiny, high-priority job many times a second, drawn into its own small picture (no window).
// usage: poke.exe <pause between jobs, ms> <seconds>. Ends by itself. Prints how many jobs ran and the slowest one.
#define COBJMACROS
#include <initguid.h>
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <stdio.h>
#include <stdlib.h>
int main(int n, char** v)
{
	const int gap = n > 1 ? atoi(v[1]) : 1; const double secs = n > 2 ? atof(v[2]) : 60;
	ID3D11Device* d; ID3D11DeviceContext* c; IDXGIDevice* x; ID3D11Texture2D* t; ID3D11RenderTargetView* r; ID3D11Query* q;
	if (FAILED(D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0, D3D11_SDK_VERSION, &d, NULL, &c))) { puts("ERROR poke: no graphics"); return 1; }
	LONG (WINAPI *pri)(HANDLE, int) = (void*) GetProcAddress(LoadLibraryA("gdi32.dll"), "D3DKMTSetProcessSchedulingPriorityClass");
	const long p1 = pri != NULL ? pri(GetCurrentProcess(), 4) : -1;   // 4 = high: this program only
	ID3D11Device_QueryInterface(d, &IID_IDXGIDevice, (void**) &x);
	const long p2 = IDXGIDevice_SetGPUThreadPriority(x, 7);
	D3D11_TEXTURE2D_DESC td = { 64, 64, 1, 1, DXGI_FORMAT_R8G8B8A8_UNORM, { 1, 0 }, D3D11_USAGE_DEFAULT, D3D11_BIND_RENDER_TARGET, 0, 0 };
	D3D11_QUERY_DESC qd = { D3D11_QUERY_EVENT, 0 };
	if (FAILED(ID3D11Device_CreateTexture2D(d, &td, NULL, &t)) || FAILED(ID3D11Device_CreateRenderTargetView(d, (ID3D11Resource*) t, NULL, &r)) || FAILED(ID3D11Device_CreateQuery(d, &qd, &q))) { puts("ERROR poke: no picture"); return 1; }
	timeBeginPeriod(1);
	LARGE_INTEGER f, a, b; QueryPerformanceFrequency(&f); QueryPerformanceCounter(&a); const LONGLONG t0 = a.QuadPart;
	unsigned long jobs = 0; double worst = 0, last = 0;
	printf("[poke] priority %lx %lx, every %d ms\n", p1, p2, gap); fflush(stdout);
	for (;;)
	{
		QueryPerformanceCounter(&a); const double now = (double) (a.QuadPart - t0) / f.QuadPart; if (now > secs) break;
		const float col[4] = { (jobs & 255) / 255.0f, 0, 0, 1 };
		ID3D11DeviceContext_ClearRenderTargetView(c, r, col); ID3D11DeviceContext_End(c, (ID3D11Asynchronous*) q); ID3D11DeviceContext_Flush(c);
		BOOL done = 0; HRESULT h; while ((h = ID3D11DeviceContext_GetData(c, (ID3D11Asynchronous*) q, &done, sizeof(done), 0)) == S_FALSE) { LARGE_INTEGER w; QueryPerformanceCounter(&w); if (w.QuadPart - a.QuadPart > f.QuadPart / 5000) Sleep(1); else SwitchToThread(); }
		QueryPerformanceCounter(&b); const double ms = 1000.0 * (b.QuadPart - a.QuadPart) / f.QuadPart; if (ms > worst) worst = ms;
		jobs++;
		if (ms > 1000) { printf("[poke] job %lu took %.0f ms at %.1f s\n", jobs, ms, now); fflush(stdout); }
		if (FAILED(h) || ID3D11Device_GetDeviceRemovedReason(d) != S_OK) { printf("[poke] the chip was reset at %.1f s, after %lu jobs\n", now, jobs); fflush(stdout); return 2; }
		if (now - last >= 10) { last = now; printf("[poke] %.0f s: %lu jobs, slowest %.1f ms\n", now, jobs, worst); fflush(stdout); worst = 0; }
		Sleep(gap);
	}
	printf("[poke] done: %lu jobs\n", jobs); return 0;
}
