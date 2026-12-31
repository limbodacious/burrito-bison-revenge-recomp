// Window, input, clock and cursor for the Windows build.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "win_files.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include <webgpu/webgpu.h>
#include <libswf/swf.h>
#include <emscripten.h>
#include <sys/mman.h>
#include <d3d12.h>
#include <d3dcommon.h>

extern void avm2_input_inject_mouse(int kind, float x, float y, int button, int click_count);
extern void avm2_input_inject_key(int is_down, int key_code, int char_code, int key_location);
extern int avm2_input_inject_wheel(SWFAppContext* app, int lines);

FILE* win_profile_open(const char* path) { return bbr_open_a(path, "w"); }

// --- clock -----------------------------------------------------------------
double emscripten_get_now(void) { return (double) SDL_GetTicksNS() / 1e6; }
void emscripten_sleep(unsigned ms) { if (ms) SDL_DelayPrecise((Uint64) ms * 1000000ull); }
// A link the game opens: only web addresses, and never in a test run.
void win_open_link(const char* url, size_t n)
{
	char s[1024];
	if (url == NULL || n >= sizeof(s) || getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP")) return;
	memcpy(s, url, n);
	s[n] = 0;
	if (strlen(s) != n || (strncmp(s, "http://", 7) != 0 && strncmp(s, "https://", 8) != 0)) return;
	const char* host = s + (s[4] == 's' ? 8 : 7);
	const size_t len = strcspn(host, "/?#");
	if (!len || len > 253 || host[0] == '.' || host[len-1] == '.') return;
	for (size_t i = 0; i < len; i++)
	{
		char c = host[i];
		if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '.')) return;
	}
	for (size_t i = 0; i < n; i++)
		if ((unsigned char)s[i] <= 32 || (unsigned char)s[i] >= 127 || strchr("\\\"<>", s[i])) return;
	if (!SDL_OpenURL(s)) fprintf(stderr, "[link] could not open web address\n");
}

static int play_frame = -1;   // frames counted by a test (BBR_PLAY): the date then follows them, so runs repeat
long long swf_now_ms(void)
{
	static int play = -1; if (play < 0) play = getenv("BBR_PLAY") != NULL || getenv("BBR_STEP") != NULL;
	if (play) return 1767225600000ll + (long long) play_frame * 1000 / 45;
	FILETIME ft; GetSystemTimeAsFileTime(&ft);
	return (long long) (((((unsigned long long) ft.dwHighDateTime << 32) | ft.dwLowDateTime) - 116444736000000000ull) / 10000ull);
}

// --- memory ----------------------------------------------------------------
void* mmap(void* at, size_t size, int prot, int flags, int fd, long long off)
{
	(void) at; (void) prot; (void) flags; (void) fd; (void) off;
	void* p = VirtualAlloc(NULL, size, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
	return p ? p : MAP_FAILED;
}
int munmap(void* p, size_t size) { (void) size; return VirtualFree(p, 0, MEM_RELEASE) ? 0 : -1; }

// --- start-up settings ------------------------------------------------------
static void default_env(const char* k, const char* v) { if (getenv(k) == NULL) _putenv_s(k, v); }
__attribute__((constructor)) static void win_defaults(void)
{
	setvbuf(stderr, NULL, _IONBF, 0); setvbuf(stdout, NULL, _IONBF, 0);
	default_env("SWF_SO_STORE_DIR", "save");     // progress is kept beside the game
	default_env("SWF_PARTIAL_UPLOAD", "1");   // as in the browser build
}

// --- one copy at a time ------------------------------------------------------
// A slow first start invites a second double click, and two copies play every sound twice. The second one
// brings the first one's window up and leaves. It runs before the other start-up code (101), so it never
// takes the running copy's records for a crash. Test runs, and BBR_MANY=1, may run several.
__attribute__((constructor(101))) static void win_one_copy(void)
{
	// SDL and wgpu are link-time imports. Later system DLLs must come from Windows.
	SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);
	if (getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP") || getenv("BBR_MANY")) return;
	HANDLE one = CreateMutexA(NULL, FALSE, "Local\\BurritoBisonRevenge_one_copy");
	if (one == NULL) return;
	const int restart = getenv("BBR_RESET") != NULL;   // win_recover.c: the old copy is on its way out
	for (int i = 0; i < 150; i++)   // 15 s: the other copy may not have its window yet, or may be closing
	{
		if (WaitForSingleObject(one, 100) != WAIT_TIMEOUT) return;   // ours, held until the program ends
		HWND w = restart ? NULL : FindWindowW(L"SDL_app", L"Burrito Bison Revenge");
		if (w == NULL) continue;
		if (IsHungAppWindow(w)) return;   // stuck: do not leave the player with that one only
		if (IsIconic(w)) ShowWindow(w, SW_RESTORE);
		SetForegroundWindow(w);
		ExitProcess(0);
	}
	MessageBoxA(NULL, "The game is already running, or still starting. Give it a moment.", "Burrito Bison Revenge",
		MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND);
	ExitProcess(0);
}

// --- surface ----------------------------------------------------------------
// The window's size and fullscreen are win_window.c's: the game is drawn into a window inside the game's own.
extern void* win_window_init(SDL_Window* w);
extern void win_window_frame(int* w, int* h);
extern void win_window_paint(void), win_window_step(void), win_window_fullscreen(void);
extern int win_window_event(const SDL_Event* e);
extern int win_window_to_stage(float x, float y, int stage_w, int stage_h, float* px, float* py);
// the controller, win_pad.c
void win_pad_init(void);
void win_pad_event(const SDL_Event *e);
void win_pad_frame(SDL_Window *w);
static SDL_Window* game_window;
static SWFAppContext* game_app;

WGPUSurface SDL_GetWGPUSurface(WGPUInstance instance, SDL_Window* window)
{
	WGPUSurfaceSourceWindowsHWND src = {0};
	src.chain.sType = WGPUSType_SurfaceSourceWindowsHWND;
	src.hinstance = GetModuleHandleW(NULL);
	win_pad_init();   // the video system is up by now
	game_window = window;
	src.hwnd = win_window_init(window);
	WGPUSurfaceDescriptor d = {0};
	d.nextInChain = (void*) &src;
	return wgpuInstanceCreateSurface(instance, &d);
}

extern void win_recover_quit(void), win_recover_d3d(void* device);   // win_recover.c
extern void win_crash_input(int click, int x, int y);   // win_crash.c

void win_fatal(const char* text)
{
	win_recover_quit();
	SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "Burrito Bison Revenge", text, NULL);
	exit(1);
}

// --- loading picture --------------------------------------------------------
// Every graphics pipeline is made before the game starts (tools/patch_warm.py), which on DirectX 12 can
// take minutes the first time. It is done on a second thread, while this one, which owns the window, keeps
// taking its messages (so Windows never calls it "Not Responding") and draws a progress bar.
#define LOAD_STEPS 40   // about how many pipelines are made; a full bar just waits for the rest
static SDL_AtomicInt load_steps, load_running;
static void (*load_work)(void*);

// called before each pipeline is made
void win_load_step(void)
{
	if (SDL_GetAtomicInt(&load_running)) SDL_AddAtomicInt(&load_steps, 1);
	else fprintf(stderr, "[pipeline] one made during play\n");   // missed by the warm-up: it may freeze
}

int win_is_loading(void) { return SDL_GetAtomicInt(&load_running); }

static int load_thread(void* arg) { load_work(arg); SDL_SetAtomicInt(&load_running, 0); return 0; }

static WGPURenderPipeline bar_pipeline(WGPUDevice device, WGPUTextureFormat format)
{
	static WGPURenderPipeline p;
	if (p != NULL) return p;
	static const char code[] =
		"@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {\n"
		"  return vec4f(f32((i << 1u) & 2u) * 2.0 - 1.0, f32(i & 2u) * 2.0 - 1.0, 0.0, 1.0);\n"
		"}\n"
		"@fragment fn fs() -> @location(0) vec4f { return vec4f(1.0); }\n";
	WGPUShaderSourceWGSL src = {0};
	src.chain.sType = WGPUSType_ShaderSourceWGSL;
	src.code.data = code;
	src.code.length = sizeof(code) - 1;
	WGPUShaderModuleDescriptor md = {0};
	md.nextInChain = &src.chain;
	WGPUShaderModule m = wgpuDeviceCreateShaderModule(device, &md);
	WGPUBlendState blend = {0};   // the colour drawn is the blend constant
	blend.color.operation = blend.alpha.operation = WGPUBlendOperation_Add;
	blend.color.srcFactor = WGPUBlendFactor_Constant;
	blend.alpha.srcFactor = WGPUBlendFactor_One;
	blend.color.dstFactor = blend.alpha.dstFactor = WGPUBlendFactor_Zero;
	WGPUColorTargetState target = {0};
	target.format = format;
	target.blend = &blend;
	target.writeMask = WGPUColorWriteMask_All;
	WGPUFragmentState fs = {0};
	fs.module = m;
	fs.entryPoint = (WGPUStringView){ "fs", 2 };
	fs.targetCount = 1;
	fs.targets = &target;
	WGPURenderPipelineDescriptor d = {0};
	d.vertex.module = m;
	d.vertex.entryPoint = (WGPUStringView){ "vs", 2 };
	d.primitive.topology = WGPUPrimitiveTopology_TriangleList;
	d.multisample.count = 1;
	d.multisample.mask = 0xFFFFFFFFu;
	d.fragment = &fs;
	p = wgpuDeviceCreateRenderPipeline(device, &d);
	wgpuShaderModuleRelease(m);
	return p;
}

static void bar_rect(WGPURenderPassEncoder pass, int x, int y, int w, int h, double r, double g, double b)
{
	const WGPUColor c = { r, g, b, 1.0 };
	wgpuRenderPassEncoderSetBlendConstant(pass, &c);
	wgpuRenderPassEncoderSetScissorRect(pass, (uint32_t) x, (uint32_t) y, (uint32_t) w, (uint32_t) h);
	wgpuRenderPassEncoderDraw(pass, 3, 1, 0, 0);
}

static void load_draw(const WGPUSurfaceConfiguration* cfg, WGPUSurface surface, WGPUQueue queue, WGPURenderPipeline p)
{
	WGPUSurfaceTexture st = {0};
	wgpuSurfaceGetCurrentTexture(surface, &st);
	if (st.texture == NULL) return;
	if (st.status != WGPUSurfaceGetCurrentTextureStatus_SuccessOptimal && st.status != WGPUSurfaceGetCurrentTextureStatus_SuccessSuboptimal)
	{
		wgpuTextureRelease(st.texture);   // minimized and the like: no picture this time
		return;
	}
	WGPUTextureView view = wgpuTextureCreateView(st.texture, NULL);
	WGPUCommandEncoder enc = wgpuDeviceCreateCommandEncoder(cfg->device, NULL);
	WGPURenderPassColorAttachment att = {0};
	att.view = view;
	att.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
	att.loadOp = WGPULoadOp_Clear;
	att.storeOp = WGPUStoreOp_Store;
	att.clearValue = (WGPUColor){ 0.0, 0.0, 0.0, 1.0 };
	WGPURenderPassDescriptor rd = {0};
	rd.colorAttachmentCount = 1;
	rd.colorAttachments = &att;
	WGPURenderPassEncoder pass = wgpuCommandEncoderBeginRenderPass(enc, &rd);
	wgpuRenderPassEncoderSetPipeline(pass, p);
	const int w = (int) cfg->width / 2, x = ((int) cfg->width - w) / 2, y = (int) cfg->height / 2 - 5;
	int done = SDL_GetAtomicInt(&load_steps);
	if (done > LOAD_STEPS) done = LOAD_STEPS;
	bar_rect(pass, x - 3, y - 3, w + 6, 16, 0.45, 0.45, 0.45);
	bar_rect(pass, x - 1, y - 1, w + 2, 12, 0.0, 0.0, 0.0);
	if (done > 0) bar_rect(pass, x, y, w * done / LOAD_STEPS, 10, 0.95, 0.6, 0.1);
	// a mark that keeps moving: one pipeline can take many seconds
	bar_rect(pass, x + (int) (SDL_GetTicks() / 6 % (Uint64) (w - 40)), y + 20, 40, 3, 0.45, 0.45, 0.45);
	wgpuRenderPassEncoderEnd(pass);
	wgpuRenderPassEncoderRelease(pass);
	WGPUCommandBuffer cmd = wgpuCommandEncoderFinish(enc, NULL);
	wgpuQueueSubmit(queue, 1, &cmd);
	wgpuSurfacePresent(surface);
	wgpuCommandBufferRelease(cmd);
	wgpuCommandEncoderRelease(enc);
	wgpuTextureViewRelease(view);
	wgpuTextureRelease(st.texture);
}

int g_win_gl;   // drawing through OpenGL (BBR_GPU=gl)

// Run work(arg) on a second thread and return when it is done. cfg: what the surface was configured with.
void win_loading(const WGPUSurfaceConfiguration* cfg, WGPUSurface surface, WGPUQueue queue, void (*work)(void*), void* arg)
{
	static Uint64 since;   // one start-up may call this more than once: the bar and its delay carry on
	if (since == 0) since = SDL_GetTicks();
	if (g_win_gl)   // OpenGL has one context: a second thread waits on it until wgpu gives up
	{
		SDL_SetAtomicInt(&load_running, 1);
		work(arg);
		SDL_SetAtomicInt(&load_running, 0);
		SDL_PumpEvents();
		return;
	}
	const WGPURenderPipeline bar = bar_pipeline(cfg->device, cfg->format);
	load_work = work;
	SDL_SetAtomicInt(&load_running, 1);
	SDL_Thread* thread = SDL_CreateThread(load_thread, "pipelines", arg);   // stack size: the program's (72 MB)
	if (thread == NULL) { work(arg); SDL_SetAtomicInt(&load_running, 0); return; }
	while (SDL_GetAtomicInt(&load_running))
	{
		SDL_Event e;
		while (SDL_PollEvent(&e))
		{
			if (e.type == SDL_EVENT_QUIT) TerminateProcess(GetCurrentProcess(), 0);   // nothing to save yet
			if (e.type == SDL_EVENT_WINDOW_EXPOSED) win_window_paint();
		}
		if (bar != NULL && SDL_GetTicks() - since > 400) load_draw(cfg, surface, queue, bar);   // a quick start shows nothing
		SDL_Delay(15);
	}
	SDL_WaitThread(thread, NULL);
	SDL_PumpEvents();
	SDL_FlushEvents(SDL_EVENT_KEY_DOWN, SDL_EVENT_MOUSE_WHEEL);   // what was typed or clicked meanwhile is not the game's
}

// --- DirectX 12: two things that make loading quicker -------------------------
// Both work by pointing wgpu_native.dll's GetProcAddress here.
//
// 1. Compiled shaders are kept. wgpu turns each shader into HLSL and has D3DCompile (d3dcompiler_47.dll) compile it at every start, which
// takes minutes. What D3DCompile gives back depends only on what goes in, so it is kept in the folder
// shader-cache beside the game and handed back when the same compiler is asked for the same thing again.
// BBR_SHADER_CACHE=0 turns this off.
typedef HRESULT (WINAPI *CompileFn)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO*, ID3DInclude*, LPCSTR, LPCSTR, UINT, UINT, ID3DBlob**, ID3DBlob**);
typedef HRESULT (WINAPI *CreateBlobFn)(SIZE_T, ID3DBlob**);
static CompileFn real_compile;
static CreateBlobFn create_blob;
static unsigned long long compiler_id;
static char cache_dir[MAX_PATH];

typedef struct { unsigned long long a, b; } Key;
typedef struct { char magic[8]; Key key; unsigned long long size, check; } CacheHead;
static const char cache_magic[8] = { 'B', 'B', 'R', 'F', 'X', 'C', '0', '1' };
static int keep_shaders;   // BBR_SHADER_CACHE
static const char gl_magic[8] = { 'B', 'B', 'R', 'G', 'L', 'P', '0', '1' };

static void mix(Key* k, const void* data, size_t n)
{
	const unsigned char* s = data;
	for (size_t i = 0; i < n; i++)
	{
		k->a = (k->a ^ s[i]) * 0x100000001b3ull;
		k->b = (k->b + s[i] + 1) * 0x9e3779b97f4a7c15ull;
		k->b ^= k->b >> 29;
	}
}
static void mix_num(Key* k, unsigned long long v) { mix(k, &v, sizeof(v)); }
static void mix_str(Key* k, const char* s) { mix_num(k, s != NULL ? strlen(s) + 1 : 0); if (s != NULL) mix(k, s, strlen(s)); }
static unsigned long long check_of(const void* data, size_t n) { Key k = { 0xcbf29ce484222325ull, 0 }; mix(&k, data, n); return k.a; }

static int cache_read(const char* path, Key key, ID3DBlob** out)
{
	HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
	if (f == INVALID_HANDLE_VALUE) return 0;
	CacheHead h;
	LARGE_INTEGER len;
	DWORD got = 0;
	ID3DBlob* blob = NULL;
	int ok = GetFileSizeEx(f, &len) && ReadFile(f, &h, sizeof(h), &got, NULL) && got == sizeof(h)
		&& memcmp(h.magic, cache_magic, 8) == 0 && h.key.a == key.a && h.key.b == key.b
		&& h.size >= 4 && h.size < (1u << 26) && (unsigned long long) len.QuadPart == sizeof(h) + h.size
		&& create_blob((SIZE_T) h.size, &blob) == S_OK;
	if (ok)
	{
		void* p = blob->lpVtbl->GetBufferPointer(blob);
		ok = ReadFile(f, p, (DWORD) h.size, &got, NULL) && got == h.size && memcmp(p, "DXBC", 4) == 0 && check_of(p, (size_t) h.size) == h.check;
		if (!ok) blob->lpVtbl->Release(blob);
	}
	CloseHandle(f);
	if (ok) *out = blob;
	return ok;
}

// written under another name and then renamed, so a game closed half way leaves no half file behind
static void cache_put(const char* path, const char* magic, Key key, const void* p, size_t size)
{
	CacheHead h;
	memcpy(h.magic, magic, 8);
	h.key = key;
	h.size = size;
	h.check = check_of(p, (size_t) h.size);
	char tmp[MAX_PATH + 80];
	int written = snprintf(tmp, sizeof(tmp), "%s.%lu.tmp", path, GetCurrentProcessId());
	if (written < 0 || (size_t) written >= sizeof(tmp)) return;
	CreateDirectoryA(cache_dir, NULL);
	if (GetFileAttributesA(cache_dir) & FILE_ATTRIBUTE_REPARSE_POINT) return;
	HANDLE f = CreateFileA(tmp, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
	if (f == INVALID_HANDLE_VALUE) return;   // a folder that cannot be written to: compile every time
	DWORD a = 0, b = 0;
	const int ok = WriteFile(f, &h, sizeof(h), &a, NULL) && a == sizeof(h) && WriteFile(f, p, (DWORD) h.size, &b, NULL) && b == h.size;
	CloseHandle(f);
	if (!ok || !MoveFileExA(tmp, path, MOVEFILE_REPLACE_EXISTING)) DeleteFileA(tmp);
}

static HRESULT WINAPI cached_compile(LPCVOID data, SIZE_T size, LPCSTR name, const D3D_SHADER_MACRO* macros, ID3DInclude* include,
                                     LPCSTR entry, LPCSTR target, UINT flags1, UINT flags2, ID3DBlob** code, ID3DBlob** errors)
{
	if (include != NULL || data == NULL || code == NULL || create_blob == NULL)   // included files are not in the key
		return real_compile(data, size, name, macros, include, entry, target, flags1, flags2, code, errors);
	Key key = { 0xcbf29ce484222325ull, 0x6a09e667f3bcc908ull };
	mix_num(&key, compiler_id);
	mix_num(&key, flags1);
	mix_num(&key, flags2);
	mix_str(&key, name);
	mix_str(&key, entry);
	mix_str(&key, target);
	for (const D3D_SHADER_MACRO* m = macros; m != NULL && m->Name != NULL; m++) { mix_str(&key, m->Name); mix_str(&key, m->Definition); }
	mix_num(&key, size);
	mix(&key, data, size);
	char path[MAX_PATH + 48];
	snprintf(path, sizeof(path), "%s\\%016llx%016llx.dxbc", cache_dir, key.a, key.b);
	if (!(GetFileAttributesA(cache_dir) & FILE_ATTRIBUTE_REPARSE_POINT) && !(GetFileAttributesA(path) & FILE_ATTRIBUTE_REPARSE_POINT) && cache_read(path, key, code))
	{
		if (errors != NULL) *errors = NULL;
		return S_OK;
	}
	const ULONGLONG t0 = GetTickCount64();
	const HRESULT r = real_compile(data, size, name, macros, include, entry, target, flags1, flags2, code, errors);
	fprintf(stderr, "[fxc] %s %s: %llu ms\n", target ? target : "", entry ? entry : "", GetTickCount64() - t0);
	if (r == S_OK && *code != NULL) cache_put(path, cache_magic, key, (*code)->lpVtbl->GetBufferPointer(*code), (*code)->lpVtbl->GetBufferSize(*code));
	return r;
}

// 2. wgpu makes three command signatures (what an indirect draw is run with) along with every pipeline, and
// Intel's driver takes up to a second over each: about 2 s a pipeline. The game has no indirect draws
// (tools/patch_warm.py stops the build if one appears), so they are never run: the first of each kind is
// made and then handed out again.
typedef HRESULT (WINAPI *CreateDeviceFn)(IUnknown*, D3D_FEATURE_LEVEL, REFIID, void**);
typedef HRESULT (STDMETHODCALLTYPE *CreateSignatureFn)(ID3D12Device*, const D3D12_COMMAND_SIGNATURE_DESC*, ID3D12RootSignature*, REFIID, void**);
static CreateDeviceFn real_create_device;
static CreateSignatureFn real_create_signature;

static HRESULT STDMETHODCALLTYPE reused_signature(ID3D12Device* device, const D3D12_COMMAND_SIGNATURE_DESC* desc,
                                                  ID3D12RootSignature* root, REFIID iid, void** out)
{
	static SRWLOCK lock = SRWLOCK_INIT;
	static struct { ID3D12Device* device; IID iid; UINT stride, node, draws; IUnknown* made; } kept[8];
	static int count;
	if (out == NULL || root == NULL || desc == NULL || desc->NumArgumentDescs != 2
	    || desc->pArgumentDescs[0].Type != D3D12_INDIRECT_ARGUMENT_TYPE_CONSTANT)   // not one of those three
		return real_create_signature(device, desc, root, iid, out);
	const UINT draws = desc->pArgumentDescs[1].Type;
	HRESULT r = S_OK;
	AcquireSRWLockExclusive(&lock);
	int i = 0;
	while (i < count && !(kept[i].device == device && kept[i].stride == desc->ByteStride && kept[i].node == desc->NodeMask
	                      && kept[i].draws == draws && memcmp(&kept[i].iid, iid, sizeof(IID)) == 0)) i++;
	if (i < count)
	{
		kept[i].made->lpVtbl->AddRef(kept[i].made);   // the caller releases its own
		*out = kept[i].made;
	}
	else
	{
		r = real_create_signature(device, desc, root, iid, out);
		if (r == S_OK && *out != NULL && count < 8)
		{
			kept[count].device = device;
			kept[count].iid = *iid;
			kept[count].stride = desc->ByteStride;
			kept[count].node = desc->NodeMask;
			kept[count].draws = draws;
			kept[count].made = (IUnknown*) *out;
			kept[count].made->lpVtbl->AddRef(kept[count].made);
			count++;
		}
	}
	ReleaseSRWLockExclusive(&lock);
	return r;
}

static HRESULT WINAPI hooked_create_device(IUnknown* adapter, D3D_FEATURE_LEVEL level, REFIID iid, void** out)
{
	const HRESULT r = real_create_device(adapter, level, iid, out);
	if (r == S_OK && out != NULL && *out != NULL) win_recover_d3d(*out);
	if (r != S_OK || out == NULL || *out == NULL || real_create_signature != NULL) return r;   // (no out: only asking whether it can)
	ID3D12Device* device = (ID3D12Device*) *out;   // every later device interface starts with these functions
	CreateSignatureFn* slot = &device->lpVtbl->CreateCommandSignature;
	DWORD was;
	if (VirtualProtect(slot, sizeof(*slot), PAGE_READWRITE, &was))
	{
		real_create_signature = *slot;
		*slot = reused_signature;
		VirtualProtect(slot, sizeof(*slot), was, &was);
	}
	return r;
}

// --- OpenGL: one copy of the window less, and fewer changes of context ------------------------------
// 1. wgpu shows a picture by copying its own window buffer to the real one (glBlitFramebuffer). Ours is made in a
// texture (win_gl_begin), so it was first drawn into that buffer: two copies of the whole window. Now the copy
// reads our texture. The first picture after the texture is made still goes the old way, and is what finds out
// whether the driver can read the texture like that. BBR_GL_DIRECT=0 turns this off.
// 2. wgpu makes its context current and then not current around every small job, and Windows has the driver hand
// over its work each time. After loading only the thread that draws uses OpenGL, so it keeps the context.
// Showing the picture needs the window's own context setting and changes it as before. BBR_GL_HOLD=0 turns this off.
static PROC (WINAPI *real_wgl)(LPCSTR);
static BOOL (WINAPI *real_make_current)(HDC, HGLRC);
static BOOL (WINAPI *real_delete_context)(HGLRC);
static void (WINAPI *gl_storage)(unsigned, int, unsigned, int, int);
static void (WINAPI *gl_blit)(int, int, int, int, int, int, int, int, unsigned, unsigned);
static void (WINAPI *gl_bind_fb)(unsigned, unsigned);
static void (WINAPI *gl_disable)(unsigned);
static int gl_watch_w, gl_watch_h, gl_frame, gl_frame_w, gl_frame_h;   // the frame's texture: its OpenGL name
static int gl_direct, gl_presenting;
static unsigned gl_fb;

static int env_on(const char* name) { const char* e = getenv(name); return e == NULL || e[0] != '0'; }

void win_gl_watch(int w, int h)   // before the frame's texture is made; 0, 0: after
{
	if (w != 0) { gl_direct = 0; gl_frame = 0; }
	gl_watch_w = w; gl_watch_h = h;
}
int win_gl_direct(void) { return gl_direct; }   // the next copy to the window reads the frame's texture

static void WINAPI on_storage(unsigned target, int levels, unsigned format, int w, int h)
{
	gl_storage(target, levels, format, w, h);
	if (gl_watch_w == 0 || target != 0x0DE1 || w != gl_watch_w || h != gl_watch_h) return;   // GL_TEXTURE_2D
	void (WINAPI *integer)(unsigned, int*) = (void*) GetProcAddress(GetModuleHandleA("opengl32.dll"), "glGetIntegerv");
	if (integer == NULL) return;
	integer(0x8069, &gl_frame);   // GL_TEXTURE_BINDING_2D
	gl_frame_w = w; gl_frame_h = h;
}
static void WINAPI on_blit(int x0, int y0, int x1, int y1, int a, int b, int c, int d, unsigned mask, unsigned filter)
{
	// upside down and the whole window: the copy that shows the picture
	if (gl_presenting && gl_frame != 0 && x0 == 0 && y1 == 0 && x1 == gl_frame_w && y0 == gl_frame_h)
	{
		if (gl_direct)
		{
			gl_bind_fb(0x8CA8, gl_fb);   // GL_READ_FRAMEBUFFER; wgpu unbinds it afterwards
			gl_disable(0x0C11);   // GL_SCISSOR_TEST: the picture's last pass can leave one, and it would cut the copy off
		}
		else
		{
			void (WINAPI *integer)(unsigned, int*) = (void*) GetProcAddress(GetModuleHandleA("opengl32.dll"), "glGetIntegerv");
			void (WINAPI *make)(int, unsigned*) = (void*) real_wgl("glGenFramebuffers");
			void (WINAPI *attach)(unsigned, unsigned, unsigned, unsigned, int) = (void*) real_wgl("glFramebufferTexture2D");
			unsigned (WINAPI *status)(unsigned) = (void*) real_wgl("glCheckFramebufferStatus");
			gl_bind_fb = (void*) real_wgl("glBindFramebuffer");
			gl_disable = (void*) GetProcAddress(GetModuleHandleA("opengl32.dll"), "glDisable");
			int was = 0;
			if (integer && make && attach && status && gl_bind_fb && gl_disable)
			{
				integer(0x8CAA, &was);   // GL_READ_FRAMEBUFFER_BINDING
				if (gl_fb == 0) make(1, &gl_fb);
				gl_bind_fb(0x8CA8, gl_fb);
				attach(0x8CA8, 0x8CE0, 0x0DE1, (unsigned) gl_frame, 0);   // GL_COLOR_ATTACHMENT0
				gl_direct = status(0x8CA8) == 0x8CD5;   // GL_FRAMEBUFFER_COMPLETE
				gl_bind_fb(0x8CA8, (unsigned) was);
			}
			if (!gl_direct) gl_frame = 0;   // not asked again
		}
	}
	gl_blit(x0, y0, x1, y1, a, b, c, d, mask, filter);
}

static DWORD gl_hold;       // the thread that keeps the context; 0: none
static HDC gl_home, at_dc;  // wgpu's own hidden window; where the context is now
static HGLRC at_rc;
static BOOL WINAPI on_make_current(HDC dc, HGLRC rc)
{
	if (gl_hold == 0) { if (rc != NULL && !gl_presenting) gl_home = dc; return real_make_current(dc, rc); }
	if (GetCurrentThreadId() != gl_hold) return real_make_current(dc, rc);
	if (rc == NULL && at_rc != NULL && at_dc == gl_home) return TRUE;
	if (rc != NULL && rc == at_rc && dc == at_dc) return TRUE;
	const BOOL ok = real_make_current(dc, rc);
	at_dc = ok ? dc : NULL; at_rc = ok ? rc : NULL;
	return ok;
}
static BOOL WINAPI on_delete_context(HGLRC rc)
{
	gl_hold = 0; at_dc = NULL; at_rc = NULL;
	return real_delete_context(rc);
}

// Round the call that shows the picture, and after the last work of a picture is handed over (tools/patch_warm.py).
double win_present_ms, win_chip_ms;   // showing it; waiting before that for the chip to finish an earlier one
static double present_from, sent_at;
void win_sent(void) { sent_at = emscripten_get_now(); }
void win_present_start(void)
{
	present_from = emscripten_get_now();
	if (sent_at > 0) win_chip_ms += present_from - sent_at;
	sent_at = 0;
	gl_presenting = 1;
}
void win_present_end(void) { gl_presenting = 0; win_present_ms += emscripten_get_now() - present_from; }

// --- Vulkan: finished pipelines are kept ----------------------------------------
// wgpu makes its pipelines without a VkPipelineCache, so only the driver's own store, if it has one, helps the next
// start. Here they all go through one, whose contents are read from shader-cache when the device is made and
// written there when loading ends. The driver checks them too, and makes what it does not find. Without the file,
// or when something fails, pipelines are made as wgpu asked. BBR_SHADER_CACHE=0 turns this off.
typedef unsigned long long VkHandle;
typedef void (WINAPI *VkAny)(void);
typedef struct { int type; const void* next; unsigned flags; size_t size; const void* data; } VkCacheInfo;
static VkAny (WINAPI *vk_instance_proc)(void*, const char*);
static VkAny (WINAPI *vk_device_proc)(void*, const char*);
static int (WINAPI *vk_create_device)(void*, const void*, const void*, void**);
static void (WINAPI *vk_destroy_device)(void*, const void*);
static int (WINAPI *vk_graphics)(void*, VkHandle, unsigned, const void*, const void*, VkHandle*);
static int (WINAPI *vk_compute)(void*, VkHandle, unsigned, const void*, const void*, VkHandle*);
static int (WINAPI *vk_cache_data)(void*, VkHandle, size_t*, void*);
static void (WINAPI *vk_cache_destroy)(void*, VkHandle, const void*);
static void (WINAPI *vk_properties)(void*, void*);
static const char vk_magic[8] = { 'B', 'B', 'R', 'V', 'K', 'P', '0', '1' };
static void* vk_device;
static VkHandle vk_cache;
static Key vk_key;
static size_t vk_had; static unsigned long long vk_had_check;   // what the file held
static char vk_path[MAX_PATH + 48];

static void vk_open(void* physical, void* device)
{
	int (WINAPI *create)(void*, const VkCacheInfo*, const void*, VkHandle*) = (void*) vk_device_proc(device, "vkCreatePipelineCache");
	vk_cache_data = (void*) vk_device_proc(device, "vkGetPipelineCacheData");
	vk_cache_destroy = (void*) vk_device_proc(device, "vkDestroyPipelineCache");
	if (create == NULL || vk_cache_data == NULL || vk_cache_destroy == NULL || vk_properties == NULL) return;
	static _Alignas(16) unsigned char about[4096];   // VkPhysicalDeviceProperties, which is under 1 KB
	vk_properties(physical, about);
	Key key = { 0xcbf29ce484222325ull, 0x6a09e667f3bcc908ull };
	mix(&key, about, 20);         // version of Vulkan and of the driver, maker, chip, kind
	mix(&key, about + 276, 16);   // pipelineCacheUUID
	vk_key = key;
	snprintf(vk_path, sizeof(vk_path), "%s\\%016llx%016llx.vkpipes", cache_dir, key.a, key.b);
	size_t n = 0;
	unsigned char* file = NULL;
	if (!(GetFileAttributesA(cache_dir) & FILE_ATTRIBUTE_REPARSE_POINT) && !(GetFileAttributesA(vk_path) & FILE_ATTRIBUTE_REPARSE_POINT))
		file = SDL_LoadFile(vk_path, &n);
	CacheHead h;
	int ok = file != NULL && n > sizeof(h) && n < (1u << 28);
	if (ok)
	{
		memcpy(&h, file, sizeof(h));
		ok = memcmp(h.magic, vk_magic, 8) == 0 && h.key.a == key.a && h.key.b == key.b && h.size == n - sizeof(h) && check_of(file + sizeof(h), (size_t) h.size) == h.check;
	}
	VkCacheInfo info = { 17, NULL, 0, ok ? (size_t) h.size : 0, ok ? file + sizeof(h) : NULL };   // VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO
	if (ok) { vk_had = (size_t) h.size; vk_had_check = h.check; }
	if (create(device, &info, NULL, &vk_cache) != 0)
	{
		vk_cache = 0; vk_had = 0;
		info.size = 0; info.data = NULL;
		if (!ok || create(device, &info, NULL, &vk_cache) != 0) vk_cache = 0;
	}
	if (vk_cache != 0) vk_device = device;
	SDL_free(file);
}
static int WINAPI on_create_device(void* physical, const void* info, const void* alloc, void** out)
{
	const int r = vk_create_device(physical, info, alloc, out);
	if (r == 0 && vk_device == NULL && vk_device_proc != NULL) vk_open(physical, *out);
	return r;
}
static void WINAPI on_destroy_device(void* device, const void* alloc)
{
	if (device != NULL && device == vk_device) { vk_cache_destroy(device, vk_cache, NULL); vk_device = NULL; vk_cache = 0; }
	vk_destroy_device(device, alloc);
}
static int WINAPI on_graphics(void* device, VkHandle cache, unsigned n, const void* infos, const void* alloc, VkHandle* out)
{
	if (cache != 0 || device != vk_device) return vk_graphics(device, cache, n, infos, alloc, out);
	const int r = vk_graphics(device, vk_cache, n, infos, alloc, out);
	return r >= 0 || n != 1 ? r : vk_graphics(device, 0, n, infos, alloc, out);
}
static int WINAPI on_compute(void* device, VkHandle cache, unsigned n, const void* infos, const void* alloc, VkHandle* out)
{
	if (cache != 0 || device != vk_device) return vk_compute(device, cache, n, infos, alloc, out);
	const int r = vk_compute(device, vk_cache, n, infos, alloc, out);
	return r >= 0 || n != 1 ? r : vk_compute(device, 0, n, infos, alloc, out);
}
static VkAny WINAPI on_device_proc(void* device, const char* name)
{
	const VkAny p = vk_device_proc(device, name);
	if (p == NULL) return p;
	if (strcmp(name, "vkCreateGraphicsPipelines") == 0) { vk_graphics = (void*) p; return (VkAny) (void*) on_graphics; }
	if (strcmp(name, "vkCreateComputePipelines") == 0) { vk_compute = (void*) p; return (VkAny) (void*) on_compute; }
	if (strcmp(name, "vkDestroyDevice") == 0) { vk_destroy_device = (void*) p; return (VkAny) (void*) on_destroy_device; }
	return p;
}
static VkAny WINAPI on_instance_proc(void* instance, const char* name)
{
	const VkAny p = vk_instance_proc(instance, name);
	if (p == NULL || instance == NULL) return p;
	if (strcmp(name, "vkGetPhysicalDeviceProperties") == 0) vk_properties = (void*) p;
	if (strcmp(name, "vkGetDeviceProcAddr") == 0) { vk_device_proc = (void*) p; return (VkAny) (void*) on_device_proc; }
	if (strcmp(name, "vkCreateDevice") == 0) { vk_create_device = (void*) p; return (VkAny) (void*) on_create_device; }
	return p;
}
static void vk_save(void)
{
	size_t n = 0;
	if (vk_device == NULL || vk_cache_data(vk_device, vk_cache, &n, NULL) != 0 || n == 0 || n >= (1u << 28) - 64) return;
	void* data = malloc(n);
	if (data == NULL) return;
	if (vk_cache_data(vk_device, vk_cache, &n, data) == 0 && !(n == vk_had && check_of(data, n) == vk_had_check))
	{
		cache_put(vk_path, vk_magic, vk_key, data, n);
		fprintf(stderr, "graphics: Vulkan pipelines saved for the next start (%zu KB, loaded %zu KB)\n", n / 1024, vk_had / 1024);
	}
	else fprintf(stderr, "graphics: Vulkan pipelines loaded from the last start (%zu KB)\n", vk_had / 1024);
	free(data);
}

// --- OpenGL: finished programs are kept -----------------------------------------
// Intel's driver compiles for up to 7 s over one program, at every start. The finished program (glGetProgramBinary)
// goes to shader-cache and is handed back when the same driver is given the same shader texts and the same names
// at the same places. A program the driver no longer takes is made again and replaces the kept one.
// wgpu asks right after compiling whether it worked, and only then links. Whether compiling is needed is known at
// the link, so it waits until then; the answer before that is yes, and a mistake in a shader is reported at the link.
// wgpu holds a lock on the OpenGL context through all of this, so one thread at a time is in here.
// BBR_SHADER_CACHE=0 turns this off.
typedef struct { unsigned id; int waiting; Key key; } GlShader;             // waiting: wgpu had it compiled, the driver has not
typedef struct { unsigned id; int n; unsigned shader[4]; Key key; } GlProgram;
static GlShader gl_shaders[64];
static GlProgram gl_programs[16];
static int gl_lost;   // more at a time than fit above: no longer followed
static int gl_loaded, gl_made;
static Uint64 gl_ns;

static void (WINAPI *gl_source)(unsigned, int, const char* const*, const int*);
static void (WINAPI *gl_compile)(unsigned);
static void (WINAPI *gl_shader_iv)(unsigned, unsigned, int*);
static void (WINAPI *gl_attach)(unsigned, unsigned);
static void (WINAPI *gl_attrib)(unsigned, unsigned, const char*);
static void (WINAPI *gl_frag)(unsigned, unsigned, const char*);
static void (WINAPI *gl_link)(unsigned);
static void (WINAPI *gl_delete)(unsigned);
static void (WINAPI *gl_program_iv)(unsigned, unsigned, int*);
static void (WINAPI *gl_param)(unsigned, unsigned, int);
static void (WINAPI *gl_get_binary)(unsigned, int, int*, unsigned*, void*);
static void (WINAPI *gl_put_binary)(unsigned, unsigned, const void*, int);
static void (WINAPI *gl_shader_log)(unsigned, int, int*, char*);
static const char* (WINAPI *gl_string)(unsigned);
static void (WINAPI *gl_integer)(unsigned, int*);
static unsigned (WINAPI *gl_error)(void);

// The parts of a key are added up, because wgpu gives the names in a different order each time.
static void gl_add(Key* k, unsigned long long kind, const void* data, size_t n)
{
	Key part = { 0xcbf29ce484222325ull, 0x6a09e667f3bcc908ull };
	mix_num(&part, kind);
	mix(&part, data, n);
	k->a += (part.a ^ part.a >> 32) * 0x9e3779b97f4a7c15ull;
	k->b += part.b;
}

static GlShader* gl_shader(unsigned id)
{
	for (int i = 0; i < 64; i++) if (gl_shaders[i].id == id) return &gl_shaders[i];
	return NULL;
}
static void gl_compile_now(unsigned id)
{
	GlShader* s = gl_shader(id);
	if (s == NULL || !s->waiting) return;
	s->waiting = 0;
	gl_compile(id);
}
static GlProgram* gl_program(unsigned id)
{
	GlProgram* free_one = NULL;
	for (int i = 0; i < 16; i++)
	{
		if (gl_programs[i].id == id) return &gl_programs[i];
		if (gl_programs[i].id == 0 && free_one == NULL) free_one = &gl_programs[i];
	}
	if (free_one == NULL) { gl_lost = 1; return NULL; }
	memset(free_one, 0, sizeof(*free_one));
	free_one->id = id;
	return free_one;
}

static void WINAPI on_source(unsigned id, int n, const char* const* text, const int* len)
{
	static int next;
	GlShader* s = gl_shader(id);
	if (s == NULL) s = gl_shader(0);
	if (s == NULL) { s = &gl_shaders[next]; next = (next + 1) % 64; gl_compile_now(s->id); }   // the oldest makes room
	int type = 0;
	gl_shader_iv(id, 0x8B4F, &type);   // GL_SHADER_TYPE
	memset(s, 0, sizeof(*s));
	s->id = id;
	for (int i = 0; i < n; i++)
		gl_add(&s->key, (unsigned long long) type << 8 | (unsigned) i, text[i], len != NULL && len[i] >= 0 ? (size_t) len[i] : strlen(text[i]));
	gl_source(id, n, text, len);
}
static void WINAPI on_compile(unsigned id)
{
	GlShader* s = gl_shader(id);
	if (s != NULL && !gl_lost) s->waiting = 1; else gl_compile(id);
}
static void WINAPI on_shader_iv(unsigned id, unsigned what, int* out)
{
	const GlShader* s = what == 0x8B81 || what == 0x8B84 ? gl_shader(id) : NULL;   // GL_COMPILE_STATUS, GL_INFO_LOG_LENGTH
	if (s != NULL && s->waiting) *out = what == 0x8B81; else gl_shader_iv(id, what, out);
}
static void WINAPI on_delete(unsigned id)
{
	for (int i = 0; i < 16; i++)   // still to be linked: it cannot be compiled once it is gone
		for (int k = 0; gl_programs[i].id != 0 && k < gl_programs[i].n; k++) if (gl_programs[i].shader[k] == id) gl_compile_now(id);
	GlShader* s = id != 0 ? gl_shader(id) : NULL;
	if (s != NULL) memset(s, 0, sizeof(*s));
	gl_delete(id);
}
static void WINAPI on_attach(unsigned program, unsigned id)
{
	GlProgram* p = gl_program(program);
	const GlShader* s = gl_shader(id);
	if (p == NULL || s == NULL || p->n == 4) { gl_lost = 1; gl_compile_now(id); }
	else { p->shader[p->n++] = id; p->key.a += s->key.a; p->key.b += s->key.b; }
	gl_attach(program, id);
}
static void gl_named(unsigned program, unsigned kind, unsigned at, const char* name)
{
	GlProgram* p = gl_program(program);
	if (p != NULL) gl_add(&p->key, (unsigned long long) kind << 32 | at, name, strlen(name));
}
static void WINAPI on_attrib(unsigned program, unsigned at, const char* name) { gl_named(program, 1, at, name); gl_attrib(program, at, name); }
static void WINAPI on_frag(unsigned program, unsigned at, const char* name) { gl_named(program, 2, at, name); gl_frag(program, at, name); }

static int gl_can_keep(void)
{
	static int can = -1;
	if (gl_lost) return 0;
	if (can >= 0) return can;
	const HMODULE gl = GetModuleHandleA("opengl32.dll");
	if (gl == NULL) return can = 0;
	gl_string = (void*) GetProcAddress(gl, "glGetString");
	gl_integer = (void*) GetProcAddress(gl, "glGetIntegerv");
	gl_error = (void*) GetProcAddress(gl, "glGetError");
	gl_program_iv = (void*) real_wgl("glGetProgramiv");
	gl_param = (void*) real_wgl("glProgramParameteri");
	gl_get_binary = (void*) real_wgl("glGetProgramBinary");
	gl_put_binary = (void*) real_wgl("glProgramBinary");
	gl_shader_log = (void*) real_wgl("glGetShaderInfoLog");
	int formats = 0;
	can = gl_string && gl_integer && gl_error && gl_program_iv && gl_param && gl_get_binary && gl_put_binary;
	if (can) gl_integer(0x87FE, &formats);   // GL_NUM_PROGRAM_BINARY_FORMATS
	can = can && formats > 0;
	if (!can) fprintf(stderr, "graphics: this OpenGL driver does not hand out finished programs: they are made at every start\n");
	return can;
}
static int gl_linked(unsigned program) { int ok = 0; gl_program_iv(program, 0x8B82, &ok); return ok; }   // GL_LINK_STATUS
static void gl_clear_errors(void) { for (int i = 0; i < 8 && gl_error() != 0; i++) {} }

// In the file, after the head: the driver's number for the format, a zero, the program.
static int gl_load(const char* path, Key key, unsigned program)
{
	if ((GetFileAttributesA(cache_dir) & FILE_ATTRIBUTE_REPARSE_POINT) || (GetFileAttributesA(path) & FILE_ATTRIBUTE_REPARSE_POINT)) return 0;   // (also: no such file)
	size_t n = 0;
	unsigned char* file = SDL_LoadFile(path, &n);
	if (file == NULL) return 0;
	const unsigned char* data = file + sizeof(CacheHead);
	CacheHead h;
	unsigned format;
	int ok = n > sizeof(h) + 8 && n < (1u << 26);
	if (ok)
	{
		memcpy(&h, file, sizeof(h));
		memcpy(&format, data, sizeof(format));
		ok = memcmp(h.magic, gl_magic, 8) == 0 && h.key.a == key.a && h.key.b == key.b && h.size == n - sizeof(h) && check_of(data, (size_t) h.size) == h.check;
	}
	if (ok)
	{
		gl_put_binary(program, format, data + 8, (int) h.size - 8);
		ok = gl_linked(program);
		gl_clear_errors();
		if (!ok) fprintf(stderr, "graphics: the OpenGL driver refused a kept program: it is made again\n");
	}
	SDL_free(file);
	return ok;
}
static void gl_save(const char* path, Key key, unsigned program)
{
	int size = 0, got = 0;
	unsigned head[2] = { 0, 0 };
	gl_program_iv(program, 0x8741, &size);   // GL_PROGRAM_BINARY_LENGTH
	if (size <= 0 || size >= (1 << 26) - 64) return;
	unsigned char* data = malloc((size_t) size + 8);
	if (data == NULL) return;
	gl_get_binary(program, size, &got, &head[0], data + 8);
	gl_clear_errors();
	memcpy(data, head, 8);
	if (got > 0 && got <= size) cache_put(path, gl_magic, key, data, (size_t) got + 8);
	free(data);
}

static void WINAPI on_link(unsigned program)
{
	const Uint64 from = SDL_GetTicksNS();
	GlProgram* p = gl_program(program);
	const int keep = p != NULL && p->n > 0 && gl_can_keep();
	char path[MAX_PATH + 48];
	if (keep)
	{
		for (unsigned i = 0; i < 3; i++)   // GL_VENDOR, GL_RENDERER, GL_VERSION, which has the driver's own version in it
		{
			const char* s = gl_string(0x1F00 + i);
			if (s != NULL) gl_add(&p->key, 16 + i, s, strlen(s));
		}
		snprintf(path, sizeof(path), "%s\\%016llx%016llx.glprog", cache_dir, p->key.a, p->key.b);
	}
	if (keep && gl_load(path, p->key, program)) gl_loaded++;
	else
	{
		for (int i = 0; p != NULL && i < p->n; i++) gl_compile_now(p->shader[i]);
		if (keep) gl_param(program, 0x8257, 1);   // GL_PROGRAM_BINARY_RETRIEVABLE_HINT
		gl_link(program);
		gl_made++;
		if (keep && gl_linked(program)) gl_save(path, p->key, program);
		else if (keep && gl_shader_log != NULL)
			for (int i = 0; i < p->n; i++)
			{
				int ok = 1;
				char text[1024] = "";
				gl_shader_iv(p->shader[i], 0x8B81, &ok);
				if (!ok) gl_shader_log(p->shader[i], sizeof(text), NULL, text);
				if (!ok) fprintf(stderr, "graphics: an OpenGL shader did not compile: %s\n", text);
			}
	}
	if (p != NULL) p->id = 0;
	gl_ns += SDL_GetTicksNS() - from;
}

static PROC WINAPI cache_wgl(LPCSTR name)
{
	static const struct { const char* name; void* real; void* ours; } taken[] = {   // the first two: for showing the picture
		{ "glTexStorage2D", &gl_storage, on_storage }, { "glBlitFramebuffer", &gl_blit, on_blit },
		{ "glShaderSource", &gl_source, on_source }, { "glCompileShader", &gl_compile, on_compile },
		{ "glGetShaderiv", &gl_shader_iv, on_shader_iv }, { "glAttachShader", &gl_attach, on_attach },
		{ "glBindAttribLocation", &gl_attrib, on_attrib }, { "glBindFragDataLocation", &gl_frag, on_frag },
		{ "glLinkProgram", &gl_link, on_link }, { "glDeleteShader", &gl_delete, on_delete } };
	static int direct = -1;
	if (direct < 0) direct = env_on("BBR_GL_DIRECT");
	const PROC p = real_wgl(name);
	if (p == NULL || ((ULONG_PTR) name >> 16) == 0) return p;
	for (int i = direct ? 0 : 2; i < (keep_shaders ? 10 : 2); i++)
		if (strcmp(name, taken[i].name) == 0) { memcpy(taken[i].real, &p, sizeof(p)); return (PROC) taken[i].ours; }
	return p;
}

// the end of the start (tools/patch_warm.py)
void win_load_report(void)
{
	if (!g_win_gl) { vk_save(); return; }
	if (gl_home != NULL && real_make_current != NULL && real_delete_context != NULL && env_on("BBR_GL_HOLD")) gl_hold = GetCurrentThreadId();
	if (keep_shaders && real_wgl != NULL)
		fprintf(stderr, "graphics: OpenGL programs: %d loaded, %d made, %.0f ms\n", gl_loaded, gl_made, (double) gl_ns / 1e6);
}


static FARPROC WINAPI cache_get_proc(HMODULE module, LPCSTR name)
{
	const FARPROC p = GetProcAddress(module, name);
	if (p == NULL || ((ULONG_PTR) name >> 16) == 0) return p;   // (a small number: by ordinal)
	if (strcmp(name, "D3D12CreateDevice") == 0)
	{
		real_create_device = (CreateDeviceFn) (void*) p;
		return (FARPROC) (void*) hooked_create_device;
	}
	if (keep_shaders && strcmp(name, "vkGetInstanceProcAddr") == 0)
	{
		vk_instance_proc = (void*) p;
		return (FARPROC) (void*) on_instance_proc;
	}
	if (!keep_shaders || strcmp(name, "D3DCompile") != 0) return p;
	const BYTE* base = (const BYTE*) module;
	const IMAGE_NT_HEADERS* nt = (const IMAGE_NT_HEADERS*) (base + ((const IMAGE_DOS_HEADER*) base)->e_lfanew);
	compiler_id = ((unsigned long long) nt->FileHeader.TimeDateStamp << 32) ^ ((unsigned long long) nt->OptionalHeader.CheckSum << 24)
		^ nt->OptionalHeader.SizeOfImage;
	create_blob = (CreateBlobFn) (void*) GetProcAddress(module, "D3DCreateBlob");
	real_compile = (CompileFn) (void*) p;
	return (FARPROC) (void*) cached_compile;
}

__attribute__((constructor)) static void win_shader_cache(void)
{
	const char* off = getenv("BBR_SHADER_CACHE");
	BYTE* base = (BYTE*) GetModuleHandleA("wgpu_native.dll");
	if (base == NULL) return;
	keep_shaders = off == NULL || off[0] != '0';
	DWORD n = GetModuleFileNameA(NULL, cache_dir, sizeof(cache_dir) - 16);
	if (!n || n >= sizeof(cache_dir) - 16) return;
	while (n > 0 && cache_dir[n - 1] != '\\') n--;
	strcpy(cache_dir + n, "shader-cache");
	const IMAGE_NT_HEADERS* nt = (const IMAGE_NT_HEADERS*) (base + ((const IMAGE_DOS_HEADER*) base)->e_lfanew);
	const IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
	if (dir.VirtualAddress == 0) return;
	for (const IMAGE_IMPORT_DESCRIPTOR* d = (const IMAGE_IMPORT_DESCRIPTOR*) (base + dir.VirtualAddress); d->Name != 0; d++)
	{
		if (d->OriginalFirstThunk == 0) continue;
		const IMAGE_THUNK_DATA* names = (const IMAGE_THUNK_DATA*) (base + d->OriginalFirstThunk);
		IMAGE_THUNK_DATA* slots = (IMAGE_THUNK_DATA*) (base + d->FirstThunk);
		for (; names->u1.AddressOfData != 0; names++, slots++)
		{
			if (IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
			const IMAGE_IMPORT_BY_NAME* by = (const IMAGE_IMPORT_BY_NAME*) (base + names->u1.AddressOfData);
			static const struct { const char* name; void* ours; void* real; } ours[] = {
				{ "GetProcAddress", cache_get_proc, NULL }, { "wglGetProcAddress", cache_wgl, &real_wgl },
				{ "wglMakeCurrent", on_make_current, &real_make_current }, { "wglDeleteContext", on_delete_context, &real_delete_context } };
			int k = 0;
			while (k < 4 && strcmp((const char*) by->Name, ours[k].name) != 0) k++;
			if (k == 4) continue;
			DWORD was;
			if (!VirtualProtect(&slots->u1.Function, sizeof(slots->u1.Function), PAGE_READWRITE, &was)) continue;
			if (ours[k].real != NULL) memcpy(ours[k].real, &slots->u1.Function, sizeof(void*));
			slots->u1.Function = (ULONG_PTR) ours[k].ours;
			VirtualProtect(&slots->u1.Function, sizeof(slots->u1.Function), was, &was);
		}
	}
}

// --- input ------------------------------------------------------------------
static int stage_pos(SWFAppContext* app, float x, float y, float* px, float* py)   // 0: beside the picture
{
	const int in = win_window_to_stage(x, y, (int) app->width, (int) app->height, px, py);
	app->mouse.stage_x = *px * 20.0f;
	app->mouse.stage_y = *py * 20.0f;
	return in;
}

// Before a picture's matrix is worked out (tools/patch_wide.py): the size it will have. The surface itself changes
// later, in win_picture_frame; without this the first picture, and the first after each resize, was made for the old
// size: the loading screen came up stretched and then snapped into place.
void win_picture_size(SWFAppContext* app)
{
	game_app = app;   // win_poll comes after the first picture: that one was 720x480, pulled over the whole window
	int w = game_app->render_width, h = game_app->render_height;
	win_window_frame(&w, &h);
	if (w > 0 && h > 0) { game_app->render_width = w; game_app->render_height = h; }
}

// Before each picture (tools/patch_scale.py). 1: it is drawn at another size from now on.
int win_picture_frame(int* w, int* h, float* scale)
{
	if (game_app == NULL) return 0;
	int nw = *w, nh = *h;
	win_window_frame(&nw, &nh);
	if (nw == *w && nh == *h) return 0;
	*w = nw; *h = nh;
	extern int bbr_wide_on(void);
	// widescreen: the picture is wider than the stage, the height gives the scale
	*scale = bbr_wide_on() ? (float) nh / (float) game_app->height : (float) nw / (float) game_app->width;
	game_app->render_width = nw; game_app->render_height = nh;
	game_app->stage_scale = *scale;
	return 1;
}

static void key_event(SWFAppContext* app, const SDL_KeyboardEvent* k)
{
	int vk = (int) MapVirtualKeyW(k->raw, MAPVK_VSC_TO_VK_EX), where = 0;
	switch (vk)
	{
		case VK_LSHIFT: vk = 16; where = 1; break;
		case VK_RSHIFT: vk = 16; where = 2; break;
		case VK_LCONTROL: vk = 17; where = 1; break;
		case VK_RCONTROL: vk = 17; where = 2; break;
		case VK_LMENU: vk = 18; where = 1; break;
		case VK_RMENU: vk = 18; where = 2; break;
	}
	if (vk <= 0 || vk > 255) return;
	SDL_Keycode c = SDL_GetKeyFromScancode(k->scancode, k->mod, false);
	int ch = c < 128 ? (int) c : 0;
	if (k->down) { app->keys.down[vk] = 1; app->keys.edge_down[vk] = 1; app->keys.last_key_down = vk; app->keys.last_key_ascii = ch; }
	else { app->keys.down[vk] = 0; app->keys.edge_up[vk] = 1; }
	avm2_input_inject_key(k->down, vk, ch, where);
}

// --- tests: BBR_REMOTE=1 takes input as lines on stdin and ignores the real mouse and keyboard ---
// "m x y" move, "d x y" press, "u x y" let go, "k code" key down, "r code" key up (stage pixels, Flash key codes)
static int remote_on(void) { static int on = -1; if (on < 0) on = getenv("BBR_REMOTE") != NULL; return on; }
static void remote_do(SWFAppContext* app, char c, float x, float y)
{
	if (!(x >= -65536 && x <= 65536 && y >= -65536 && y <= 65536)) return;
	if (c == 'k' && (int) x == 1000) { extern void win_left(void); win_left(); return; }
	// F9 and F11 work the window, not the game
	if ((c == 'k' || c == 'r') && ((int) x == 120 || (int) x == 122))
	{
		if (c == 'k') { if ((int) x == 120) win_window_step(); else win_window_fullscreen(); }
		return;
	}
	if (c == 'k' || c == 'r')
	{
		const int vk = (int) x & 255, down = c == 'k';
		app->keys.down[vk] = down;
		if (down) { app->keys.edge_down[vk] = 1; app->keys.last_key_down = vk; } else app->keys.edge_up[vk] = 1;
		avm2_input_inject_key(down, vk, 0, 0);
		return;
	}
	if (c != 'm' && c != 'd' && c != 'u') return;
	app->mouse.stage_x = x * 20.0f; app->mouse.stage_y = y * 20.0f;
	if (c == 'd') { app->mouse.button_down = 1; app->mouse.clicked = 1; }
	if (c == 'u') { app->mouse.button_down = 0; app->mouse.released = 1; }
	avm2_input_inject_mouse(c == 'm' ? 0 : c == 'd' ? 1 : 2, x, y, 0, c == 'd');
}
static void remote_poll(SWFAppContext* app)
{
	static char buf[4096]; static DWORD len;
	const HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
	DWORD ready = 0, got = 0;
	if (PeekNamedPipe(in, NULL, 0, NULL, &ready, NULL) && ready > 0 &&
	    ReadFile(in, buf + len, ready < sizeof(buf) - 1 - len ? ready : (DWORD) sizeof(buf) - 1 - len, &got, NULL)) len += got;
	buf[len] = 0;
	char* nl = strchr(buf, '\n');
	if (nl == NULL) { if (len == sizeof(buf) - 1) len = 0; return; }
	*nl = 0;
	char c = 0; float x = 0, y = 0;   // one line a frame, so a press and its release are never in the same frame
	sscanf(buf, "%c %f %f", &c, &x, &y);
	len -= (DWORD) (nl + 1 - buf); memmove(buf, nl + 1, len + 1);
	remote_do(app, c, x, y);
}

// BBR_PLAY=<file>: the same input on the same frames every time, so two builds can be compared picture by
// picture. A line is "<frame> <line as above>", in order; "<frame> s 0 0" stops there till stdin says "g".
static void play_poll(SWFAppContext* app)
{
	static FILE* f; static int tried, at = -1; static char c; static float x, y;
	if (!tried) { tried = 1; const char* e = getenv("BBR_PLAY"); if (e != NULL) f = fopen(e, "r"); }
	if (f == NULL) return;
	const int frame = ++play_frame;
	for (;;)
	{
		if (at < 0 && fscanf(f, "%d %c %f %f", &at, &c, &x, &y) != 4) { fclose(f); f = NULL; fprintf(stderr, "[play] end\n"); return; }
		if (at > frame) return;
		at = -1;
		if (c != 's') { remote_do(app, c, x, y); continue; }
		fprintf(stderr, "[play] %d\n", frame);
		char got = 0; DWORD n = 0;
		const HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
		while (got != 'g')
		{
			DWORD ready = 0;
			SDL_PumpEvents(); SDL_Delay(5);
			if (!PeekNamedPipe(in, NULL, 0, NULL, &ready, NULL)) exit(1);
			if (ready > 0) ReadFile(in, &got, 1, &n, NULL);
		}
	}
}

// BBR_STEP=<n>: every n frames print the state, then wait for lines on stdin up to "g". The lines are done
// one a frame from there on, so a run depends on what was clicked and on which frame, not on the clock.
static void step_poll(SWFAppContext* app, int every)
{
	extern void bbr_state_print(int frame);
	static char buf[8192]; static DWORD len; static char queue[64][48]; static int head, tail;
	const HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
	const int frame = ++play_frame;
	if (frame % every == 0)
	{
		_lock_file(stderr);   // other threads print too: keep the line whole
		bbr_state_print(frame);
		_unlock_file(stderr);
		for (;;)
		{
			char* nl;
			buf[len] = 0;
			if ((nl = strchr(buf, '\n')) != NULL)
			{
				*nl = 0;
				const int go = buf[0] == 'g';
				if (!go && tail - head < 64) snprintf(queue[tail++ % 64], 48, "%s", buf);
				len -= (DWORD) (nl + 1 - buf); memmove(buf, nl + 1, len + 1);
				if (go) break;
				continue;
			}
			DWORD ready = 0, got = 0;
			SDL_PumpEvents();
			if (!PeekNamedPipe(in, NULL, 0, NULL, &ready, NULL)) exit(1);
			if (len == sizeof(buf) - 1) exit(1);
			if (ready == 0) { SDL_Delay(1); continue; }
			if (ReadFile(in, buf + len, ready < sizeof(buf) - 1 - len ? ready : (DWORD) sizeof(buf) - 1 - len, &got, NULL)) len += got;
		}
	}
	if (head < tail)
	{
		char c = 0; float x = 0, y = 0;
		sscanf(queue[head++ % 64], "%c %f %f", &c, &x, &y);
		remote_do(app, c, x, y);
	}
}

// pause_when_away: a flight pauses when another window is in front for a tenth of a second (F9 and F11 can lose the
// front for a moment). Test runs only with BBR_PAUSE_AWAY=1; there "k 1000" stands for leaving the window.
static Uint64 away_since;
void win_left(void) { away_since = SDL_GetTicks(); }
static void away_poll(void)
{
	extern int bbr_in_flight(void);
	extern void bbr_game_pause(void), win_pad_still(void);
	if (away_since == 0 || SDL_GetTicks() - away_since < 100) return;
	away_since = 0;
	win_pad_still();
	const char* e = getenv("BBR_PAUSE_AWAY");
	if ((e != NULL ? e[0] == '0' : remote_on() || getenv("BBR_STEP") != NULL) || !bbr_in_flight()) return;
	bbr_game_pause();
}

int win_poll(SWFAppContext* app)
{
	game_app = app;
	static int every = -1;
	if (every < 0) { const char* e = getenv("BBR_STEP"); every = e ? atoi(e) : 0; }
	if (every > 0) step_poll(app, every);
	else if (remote_on()) { if (getenv("BBR_PLAY") != NULL) play_poll(app); else remote_poll(app); }
	static unsigned held;
	static float last_x, last_y;
	SDL_Event e;
	float x, y;
	static unsigned beside;   // buttons pressed in the black: the game hears nothing of them
	win_pad_frame(game_window);
	away_poll();
	while (SDL_PollEvent(&e))
	{
		win_pad_event(&e);
		if (remote_on() && e.type != SDL_EVENT_QUIT && e.type != SDL_EVENT_WINDOW_EXPOSED) continue;
		if (win_window_event(&e)) continue;
		switch (e.type)
		{
			case SDL_EVENT_QUIT: win_recover_quit(); return 1;
			case SDL_EVENT_KEY_DOWN: case SDL_EVENT_KEY_UP: win_crash_input(0, 0, 0); key_event(app, &e.key); break;
			case SDL_EVENT_MOUSE_MOTION:
				stage_pos(app, e.motion.x, e.motion.y, &x, &y);
				win_crash_input(0, 0, 0);
				last_x = x; last_y = y;
				avm2_input_inject_mouse(0, x, y, 0, 0);
				break;
			case SDL_EVENT_MOUSE_BUTTON_DOWN: case SDL_EVENT_MOUSE_BUTTON_UP:
			{
				if (e.button.button > 3) break;
				const int b = e.button.button - 1;   // SDL left, middle, right = Flash 0, 1, 2
				const int in = stage_pos(app, e.button.x, e.button.y, &x, &y);
				if (e.button.down && !in) { beside |= 1u << b; break; }
				if (!e.button.down && (beside & (1u << b))) { beside &= ~(1u << b); break; }
				last_x = x; last_y = y;
				if (e.button.down) win_crash_input(1, (int) x, (int) y);
				if (b == 0)
				{
					app->mouse.button_down = e.button.down;
					if (e.button.down) app->mouse.clicked = 1; else app->mouse.released = 1;
				}
				if (e.button.down) held |= 1u << b; else held &= ~(1u << b);
				if (getenv("BBR_INPUT")) fprintf(stderr, "[input] button %d down %d at %.0f,%.0f\n", b, e.button.down, x, y);
				avm2_input_inject_mouse(e.button.down ? 1 : 2, x, y, b, e.button.down ? (e.button.clicks % 2 ? 1 : 2) : 0);
				break;
			}
			case SDL_EVENT_MOUSE_WHEEL:
				if (e.wheel.integer_y) avm2_input_inject_wheel(app, e.wheel.integer_y * 3);
				break;
			case SDL_EVENT_WINDOW_FOCUS_GAINED: away_since = 0; break;
			case SDL_EVENT_WINDOW_FOCUS_LOST:    // let go of what is held, or it sticks
				away_since = SDL_GetTicks();
				for (int b = 0; b < 3; b++) if (held & (1u << b)) avm2_input_inject_mouse(2, last_x, last_y, b, 0);
				held = 0; app->mouse.button_down = 0;
				for (int k = 0; k < 256; k++) if (app->keys.down[k]) { app->keys.down[k] = 0; avm2_input_inject_key(0, k, 0, 0); }
				break;
		}
	}
	return 0;
}

void avm2_live_cursor_js(const char* name)
{
	static SDL_Cursor* c[3];
	if (!strcmp(name, "none")) { SDL_HideCursor(); return; }
	const int i = !strcmp(name, "pointer") ? 1 : !strcmp(name, "text") ? 2 : 0;
	if (c[i] == NULL) c[i] = SDL_CreateSystemCursor(i == 1 ? SDL_SYSTEM_CURSOR_POINTER : i == 2 ? SDL_SYSTEM_CURSOR_TEXT : SDL_SYSTEM_CURSOR_DEFAULT);
	SDL_SetCursor(c[i]);
	SDL_ShowCursor();
}

// --- speed report: BBR_FPS=1 prints a line a second; BBR_FPS=2 also drops the 45 fps limit ---
double win_wait_ms, win_submit_ms;   // time inside "next picture please" and "draw this", from render_webgpu.c
static double cpu_ms(void)
{
	FILETIME a, b, k, u;
	GetThreadTimes(GetCurrentThread(), &a, &b, &k, &u);
	return ((((unsigned long long) k.dwHighDateTime << 32) | k.dwLowDateTime) + (((unsigned long long) u.dwHighDateTime << 32) | u.dwLowDateTime)) / 1e4;
}
// slow-moments.log beside the program: every picture that took over a tenth of a second and where the time went, and
// once a minute how many glow layers were painted and left out (tools/patch_keep.py). Not in test runs.
unsigned win_keep_painted, win_keep_left;
extern unsigned tessCacheMisses;   // shapes worked out so far
extern void win_crash_slow(const char* line), win_crash_frame(double took), win_crash_input(int click, int x, int y);   // win_crash.c
static void slow_log(double elapsed, double present, int objects)
{
	static int steps; steps++;
	static double cpu0, wait0, submit0, said; static unsigned shapes0; static int lines, off = -1; static char path[MAX_PATH + 32];
	const double cpu = cpu_ms(), now = emscripten_get_now();
	if (off < 0)
	{
		extern int win_logs(void);   // win_settings.c
		off = !win_logs() || getenv("BBR_REMOTE") || getenv("BBR_PLAY") || getenv("BBR_STEP");
		DWORD n = GetModuleFileNameA(NULL, path, MAX_PATH);
		if (!n || n >= MAX_PATH) { off = 1; return; }
		while (n > 0 && path[n - 1] != '\\') n--;
		strcpy(path + n, "slow-moments.log");
		said = now;
	}
	const int slow = elapsed > 100.0, minute = now - said >= 60000.0;
	if (!off && (slow || minute) && lines < 2000)
	{
		static long kept = -1;   // earlier runs stay, up to a size
		if (kept < 0) { FILE* old = fopen(path, "rb"); if (old != NULL) { fseek(old, 0, SEEK_END); kept = ftell(old); fclose(old); } else kept = 0; }
		FILE* f = bbr_open_a(path, lines == 0 && kept > 300000 ? "w" : "a");
		if (f != NULL)
		{
			if (lines == 0) fprintf(f, "--- a new start ---\n");
			if (slow)
			{
				char line[240];
				snprintf(line, sizeof(line), "%.1f s: %.0f ms, of it game %.0f, drawing %.0f | processor %.0f, waiting for the screen %.0f, handing over %.0f | %u new shapes, %d objects",
				        now / 1000.0, elapsed, elapsed - present, present, cpu - cpu0, win_wait_ms - wait0, win_submit_ms - submit0,
				        tessCacheMisses - shapes0, objects);
				fprintf(f, "%s\n", line);
				win_crash_slow(line);
			}
			if (minute) fprintf(f, "%.1f s: %.1f steps a second (45 = full speed); glow layers painted %u, left out %u\n", now / 1000.0, steps * 1000.0 / (now - said), win_keep_painted, win_keep_left);
			fclose(f);
			lines++;
		}
	}
	if (minute) { said = now; steps = 0; }
	cpu0 = cpu; wait0 = win_wait_ms; submit0 = win_submit_ms; shapes0 = tessCacheMisses;
}

int swf_perf_report(double elapsed_ms, double budget_ms, double present_ms, int live_obj, int live_arr)
{
	slow_log(elapsed_ms, present_ms, live_obj);
	win_crash_frame(elapsed_ms);
	static int on = -1, frames, late; static double t0, work, present, worst, cpu0, was[5];   // wait, submit, cpu, present, chip at the last frame
	(void) budget_ms; (void) live_arr;
	if (on < 0) { const char* e = getenv("BBR_FPS"); on = e ? atoi(e) : 0; t0 = emscripten_get_now(); }
	if (!on) return 0;
	frames++; work += elapsed_ms - present_ms; present += present_ms;
	if (elapsed_ms > worst) worst = elapsed_ms;
	if (elapsed_ms > 28.0) late++;   // a picture that missed its turn at 45 a second
	const double cpu = cpu_ms();
	if (elapsed_ms > 60.0)   // a stutter: where its time went
		fprintf(stderr, "[slow] %.0f ms: script %.0f  draw %.0f  cpu %.0f  wait %.0f  submit %.0f  objects %d  present %.0f  chip %.0f\n",
		        elapsed_ms, elapsed_ms - present_ms, present_ms, cpu - was[2], win_wait_ms - was[0], win_submit_ms - was[1], live_obj,
		        win_present_ms - was[3], win_chip_ms - was[4]);
	was[0] = win_wait_ms; was[1] = win_submit_ms; was[2] = cpu; was[3] = win_present_ms; was[4] = win_chip_ms;
	const double dt = emscripten_get_now() - t0;
	if (dt >= 1000.0)
	{
		fprintf(stderr, "[fps] %.1f  script %.1f ms  draw %.1f ms  worst %.0f ms  objects %d | cpu %.1f  wait %.1f  submit %.1f  late %d  present %.1f  chip %.1f\n",
		        frames * 1000.0 / dt, work / frames, present / frames, worst, live_obj, (cpu - cpu0) / frames, win_wait_ms / frames, win_submit_ms / frames, late,
		        win_present_ms / frames, win_chip_ms / frames);
		cpu0 = cpu; win_wait_ms = win_submit_ms = win_present_ms = win_chip_ms = was[0] = was[1] = was[3] = was[4] = 0;
		fflush(stderr);
		frames = late = 0; work = present = worst = 0; t0 += dt;
	}
	return on == 2;
}

// --- text input state ---------------------------------------------------------
// The browser build fills these in render_webgpu.c; only the ActionScript 1/2 loop in swf.c reads them.
int g_text_input_ring[64], g_text_input_ring_head = 0, g_text_input_ring_tail = 0;
int g_window_focus_lost = 0;
char g_ime_compose_text[256], g_ime_commit_text[256];
int g_ime_compose_pending = 0, g_ime_commit_pending = 0;
