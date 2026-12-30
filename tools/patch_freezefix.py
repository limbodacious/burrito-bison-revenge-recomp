"""The graphics driver reset on an Intel HD 520. OpenGL is the way out: Vulkan and DX12 both freeze this chip.

BBR_FREEZEFIX=1   Vulkan is asked for under the application name "Unity", version 1. Intel's driver has
                  settings per application name, and for that one it switches some on for this chip
                  generation. What they do is not known. Nothing the game draws is changed.
                  A line "graphics: Vulkan asked as Unity" shows it took.
(nothing set)     OpenGL instead of Vulkan on the chips of that family (Intel's 6th generation, device numbers
                  0x19..), unless BBR_GPU or settings.ini names a renderer. Other PCs keep Vulkan and change over
                  after their first freeze (winport/win_recover.c).
BBR_FREEZEFIX=0   none of this.

Runs on render_webgpu.c after every other patch: apply(rel, text) -> text."""

MARK = "bbr_freezefix_vulkan"

STEPS = [
    ("static void request_adapter_sync(WebGPURenderContext* ctx,\n",
     "static void bbr_freezefix_vulkan(void);   // both at the end of this file (tools/patch_freezefix.py)\n"
     "static void bbr_freezefix_gl(WebGPURenderContext* ctx, const WGPURequestAdapterOptions* opts);\n"
     "static void request_adapter_sync(WebGPURenderContext* ctx,\n"),
    # before the instance: wgpu makes its Vulkan instance inside this call
    ("\tctx->instance = wgpuCreateInstance(&inst_desc);\n",
     "\tbbr_freezefix_vulkan();\n"
     "\tctx->instance = wgpuCreateInstance(&inst_desc);\n"),
    # before anything asks which driver it got
    ("\t\trequest_adapter_sync(ctx, &opts);\n\t\twin_gpu_name(ctx->adapter);\n",
     "\t\trequest_adapter_sync(ctx, &opts);\n"
     "\t\tbbr_freezefix_gl(ctx, &opts);\n"
     "\t\twin_gpu_name(ctx->adapter);\n"),
    # OpenGL that is not there is no reason to stop: bbr_freezefix_gl then asks the usual way
    ("\tif (ctx->adapter == NULL) win_fatal(\"This PC's graphics card or driver could not be started.\");\n",
     "\tif (ctx->adapter == NULL && opts->backendType != WGPUBackendType_OpenGL) win_fatal(\"This PC's graphics card or driver could not be started.\");\n"),
]

END = r"""
// --- The graphics driver reset (tools/patch_freezefix.py) ---
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static int bbr_freezefix(void)   // 0 off, 1 the application name, 2 OpenGL on the chip that freezes
{
	static int how = -1;
	if (how < 0)
	{
		const char* e = getenv("BBR_FREEZEFIX");
		how = e == NULL || !strcmp(e, "gl") ? 2 : !strcmp(e, "1") ? 1 : 0;
	}
	return how;
}

// The layouts of VkApplicationInfo and VkInstanceCreateInfo; there are no Vulkan headers here.
typedef struct { int sType; const void* pNext; const char* name; uint32_t version; const char* engine; uint32_t engine_version, api; } FixVkApp;
typedef struct { int sType; const void* pNext; uint32_t flags; const FixVkApp* app; uint32_t layer_n; const char* const* layers; uint32_t ext_n; const char* const* exts; } FixVkInstance;
typedef void* (*FixGipa)(void*, const char*);
typedef int (*FixCreate)(const FixVkInstance*, const void*, void**);
static FARPROC (WINAPI *fix_get_proc)(HMODULE, LPCSTR);
static FixGipa fix_gipa;
static FixCreate fix_create;

static int fix_vk_create(const FixVkInstance* given, const void* alloc, void** out)
{
	FixVkInstance ci = *given;
	FixVkApp app = {0};   // 0 is this structure's own type number
	if (given->app != NULL) app = *given->app;
	app.name = "Unity";
	app.version = 1;   // the driver wants both
	ci.app = &app;
	fprintf(stderr, "graphics: Vulkan asked as Unity\n");
	return fix_create(&ci, alloc, out);
}

static void* fix_vk_gipa(void* instance, const char* name)
{
	void* p = fix_gipa(instance, name);
	if (p == NULL || name == NULL || strcmp(name, "vkCreateInstance")) return p;
	fix_create = (FixCreate) p;
	return (void*) fix_vk_create;
}

static FARPROC WINAPI fix_proc_address(HMODULE module, LPCSTR name)
{
	FARPROC p = fix_get_proc(module, name);
	if (p == NULL || ((uintptr_t) name >> 16) == 0 || strcmp(name, "vkGetInstanceProcAddr")) return p;   // under 64K it is a number
	fix_gipa = (FixGipa) p;
	return (FARPROC) fix_vk_gipa;
}

// wgpu_native.dll looks Vulkan up with GetProcAddress: its import of that is pointed here, in this process only.
static void bbr_freezefix_vulkan(void)
{
	if (bbr_freezefix() != 1 || fix_get_proc != NULL) return;
	char* base = (char*) GetModuleHandleA("wgpu_native.dll");
	if (base == NULL) return;
	const IMAGE_NT_HEADERS* nt = (const IMAGE_NT_HEADERS*) (base + ((const IMAGE_DOS_HEADER*) base)->e_lfanew);
	const DWORD at = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
	for (const IMAGE_IMPORT_DESCRIPTOR* d = (const IMAGE_IMPORT_DESCRIPTOR*) (base + at); at != 0 && d->Name != 0; d++)
	{
		if (d->OriginalFirstThunk == 0) continue;
		const IMAGE_THUNK_DATA* names = (const IMAGE_THUNK_DATA*) (base + d->OriginalFirstThunk);
		IMAGE_THUNK_DATA* slots = (IMAGE_THUNK_DATA*) (base + d->FirstThunk);
		for (; names->u1.AddressOfData != 0; names++, slots++)
		{
			if (IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
			const IMAGE_IMPORT_BY_NAME* by = (const IMAGE_IMPORT_BY_NAME*) (base + names->u1.AddressOfData);
			if (strcmp((const char*) by->Name, "GetProcAddress")) continue;
			DWORD was;
			if (!VirtualProtect(&slots->u1.Function, sizeof(slots->u1.Function), PAGE_READWRITE, &was)) return;
			fix_get_proc = (FARPROC (WINAPI *)(HMODULE, LPCSTR)) (uintptr_t) slots->u1.Function;
			slots->u1.Function = (uintptr_t) fix_proc_address;
			VirtualProtect(&slots->u1.Function, sizeof(slots->u1.Function), was, &was);
			return;
		}
	}
	fprintf(stderr, "graphics: BBR_FREEZEFIX=1 did nothing, wgpu_native.dll has no GetProcAddress to point away\n");
}

static void bbr_freezefix_gl(WebGPURenderContext* ctx, const WGPURequestAdapterOptions* opts)
{
	const char* asked = getenv("BBR_GPU");
	if (ctx->adapter == NULL && asked != NULL && !strcmp(asked, "gl"))   // this PC has no OpenGL for it: the usual way
	{
		WGPURequestAdapterOptions usual = *opts;
		usual.backendType = WGPUBackendType_Undefined;
		fprintf(stderr, "graphics: no OpenGL here, back to the usual way\n");
		request_adapter_sync(ctx, &usual);
		return;
	}
	if (bbr_freezefix() != 2 || asked != NULL || ctx->adapter == NULL) return;
	WGPUAdapterInfo i = {0};
	wgpuAdapterGetInfo(ctx->adapter, &i);
	const int that_chip = i.vendorID == 0x8086 && i.deviceID >> 8 == 0x19 && i.backendType != WGPUBackendType_OpenGL;
	wgpuAdapterInfoFreeMembers(i);
	if (!that_chip) return;
	const WGPUAdapter first = ctx->adapter;
	WGPURequestAdapterOptions gl = *opts;
	gl.backendType = WGPUBackendType_OpenGL;
	ctx->adapter = NULL;
	request_adapter_sync(ctx, &gl);
	if (ctx->adapter == NULL) { ctx->adapter = first; return; }   // no OpenGL: as before
	wgpuAdapterRelease(first);
}
"""


def apply(rel, text):
    if not rel.replace("\\", "/").endswith("render_webgpu.c") or MARK in text:
        return text
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"{rel}: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text + END
