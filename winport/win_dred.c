// BBR_DRED=1 (with BBR_GPU=dx12): when the graphics chip hangs, print the command it stopped on.
// DirectX 12 keeps that record itself (Device Removed Extended Data); nothing is installed or set in Windows.
#include <initguid.h>
#include <windows.h>
#define COBJMACROS
#include <d3d12.h>
#include <stdio.h>
#include <stdlib.h>

static ID3D12Device* g_dev;
static int g_done;

static const char* op_name(D3D12_AUTO_BREADCRUMB_OP o)
{
	static const char* const names[] = { "SetMarker", "BeginEvent", "EndEvent", "DrawInstanced", "DrawIndexedInstanced",
		"ExecuteIndirect", "Dispatch", "CopyBufferRegion", "CopyTextureRegion", "CopyResource", "CopyTiles",
		"ResolveSubresource", "ClearRenderTargetView", "ClearUnorderedAccessView", "ClearDepthStencilView",
		"ResourceBarrier", "ExecuteBundle", "Present", "ResolveQueryData", "BeginSubmission", "EndSubmission" };
	static char other[16];
	if ((unsigned) o < sizeof(names) / sizeof(names[0])) return names[o];
	snprintf(other, sizeof(other), "op%d", (int) o);
	return other;
}

// Before the first device exists (wgpu makes one while it looks for adapters).
void win_dred_start(void)
{
	if (getenv("BBR_DRED") == NULL) return;
	HMODULE m = LoadLibraryExA("d3d12.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	PFN_D3D12_GET_DEBUG_INTERFACE get = m ? (PFN_D3D12_GET_DEBUG_INTERFACE) (void*) GetProcAddress(m, "D3D12GetDebugInterface") : NULL;
	ID3D12DeviceRemovedExtendedDataSettings* s = NULL;
	if (get == NULL || FAILED(get(&IID_ID3D12DeviceRemovedExtendedDataSettings, (void**) &s))) { fprintf(stderr, "[dred] not available\n"); return; }
	ID3D12DeviceRemovedExtendedDataSettings_SetAutoBreadcrumbsEnablement(s, D3D12_DRED_ENABLEMENT_FORCED_ON);
	ID3D12DeviceRemovedExtendedDataSettings_SetPageFaultEnablement(s, D3D12_DRED_ENABLEMENT_FORCED_ON);
	ID3D12DeviceRemovedExtendedDataSettings_Release(s);
}

// After wgpu has its device. D3D12 gives one device per adapter, so this is the same one.
void win_dred_device(void)
{
	if (getenv("BBR_DRED") == NULL || getenv("BBR_GPU") == NULL || g_dev != NULL || g_done) return;
	HMODULE m = GetModuleHandleA("d3d12.dll");
	PFN_D3D12_CREATE_DEVICE make = m ? (PFN_D3D12_CREATE_DEVICE) (void*) GetProcAddress(m, "D3D12CreateDevice") : NULL;
	if (make == NULL || FAILED(make(NULL, D3D_FEATURE_LEVEL_11_0, &IID_ID3D12Device, (void**) &g_dev))) g_dev = NULL;
	fprintf(stderr, "[dred] %s\n", g_dev ? "watching" : "no device");
}

void win_dred_check(void)
{
	if (g_dev == NULL) return;
	const HRESULT why = ID3D12Device_GetDeviceRemovedReason(g_dev);
	if (why == S_OK) return;
	ID3D12Device* dev = g_dev;
	g_dev = NULL; g_done = 1;   // report once
	fprintf(stderr, "[dred] device removed 0x%08lX\n", (unsigned long) why);
	ID3D12DeviceRemovedExtendedData* d = NULL;
	HRESULT r = ID3D12Device_QueryInterface(dev, &IID_ID3D12DeviceRemovedExtendedData, (void**) &d);
	if (FAILED(r)) { fprintf(stderr, "[dred] no record object 0x%08lX\n", (unsigned long) r); fflush(stderr); return; }
	D3D12_DRED_AUTO_BREADCRUMBS_OUTPUT o = {0};
	r = ID3D12DeviceRemovedExtendedData_GetAutoBreadcrumbsOutput(d, &o);
	int lists = 0;
	for (const D3D12_AUTO_BREADCRUMB_NODE* n = SUCCEEDED(r) ? o.pHeadAutoBreadcrumbNode : NULL; n != NULL; n = n->pNext) lists++;
	fprintf(stderr, "[dred] record 0x%08lX, %d command lists\n", (unsigned long) r, lists);
	if (SUCCEEDED(r))
		for (const D3D12_AUTO_BREADCRUMB_NODE* n = o.pHeadAutoBreadcrumbNode; n != NULL; n = n->pNext)
		{
			const UINT done = n->pLastBreadcrumbValue ? *n->pLastBreadcrumbValue : 0, all = n->BreadcrumbCount;
			if (done >= all) continue;   // finished
			UINT seen[64] = {0};
			for (UINT i = 0; i < done; i++) seen[n->pCommandHistory[i % 65536] & 63]++;
			fprintf(stderr, "[dred] stopped in list \"%s\" after %u of %u commands; done before it:", n->pCommandListDebugNameA ? n->pCommandListDebugNameA : "?", done, all);
			for (int k = 0; k < 64; k++) if (seen[k]) fprintf(stderr, " %s=%u", op_name((D3D12_AUTO_BREADCRUMB_OP) k), seen[k]);
			fprintf(stderr, "\n");
			for (UINT i = done > 12 ? done - 12 : 0; i < all && i < done + 6; i++)
				fprintf(stderr, "[dred] %s %u %s\n", i == done ? ">>" : "  ", i, op_name(n->pCommandHistory[i % 65536]));
		}
	D3D12_DRED_PAGE_FAULT_OUTPUT p = {0};
	r = ID3D12DeviceRemovedExtendedData_GetPageFaultAllocationOutput(d, &p);
	fprintf(stderr, "[dred] page fault record 0x%08lX, address 0x%llx\n", (unsigned long) r, (unsigned long long) p.PageFaultVA);
	if (SUCCEEDED(r) && p.PageFaultVA != 0)
	{
		for (const D3D12_DRED_ALLOCATION_NODE* a = p.pHeadRecentFreedAllocationNode; a != NULL; a = a->pNext)
			fprintf(stderr, "[dred]   freed there: %s\n", a->ObjectNameA ? a->ObjectNameA : "?");
	}
	ID3D12DeviceRemovedExtendedData_Release(d);
	fflush(stderr);
}
