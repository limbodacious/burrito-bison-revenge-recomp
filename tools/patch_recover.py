"""Renderer changes for a reset of the graphics driver (winport/win_recover.c): register the device lost
callback, watch the error callback and each frame, and remember the adapter and the last pass for the log.
tools/patch_win.py calls apply(text) after its other patch files and before its HAND list."""
NATIVE = "#if !defined(__EMSCRIPTEN__) && !defined(OFFSCREEN_RENDER)\n"

STEPS = [
    ("static void on_uncaptured_error(const WGPUDevice* device, WGPUErrorType type,\n"
     "                                struct WGPUStringView message, void* u1, void* u2)\n{\n"
     "\t(void)device;(void)u1;(void)u2;\n",
     NATIVE +
     "extern void win_recover_lost(const WGPUDevice*, WGPUDeviceLostReason, struct WGPUStringView, void*, void*);\n"
     "extern void win_recover_error(const char*, size_t), win_recover_adapter(WGPUAdapter);\n"
     "extern void win_recover_frame(void), win_recover_quit(void);\n"
     "extern unsigned win_crash_sending(void); extern void win_crash_sent(void), win_crash_done(unsigned);   // win_crash.c\n"
     "extern void win_crash_load(unsigned long long, unsigned long long);\n"
     "static void crash_frame_done(WGPUQueueWorkDoneStatus status, WGPUStringView message, void* id, void* u2)\n"
     "{\n\t(void)message; (void)u2;\n"
     "\tif (status == WGPUQueueWorkDoneStatus_Success) win_crash_done((unsigned)(uintptr_t)id);\n}\n"
     "#endif\n"
     "static void on_uncaptured_error(const WGPUDevice* device, WGPUErrorType type,\n"
     "                                struct WGPUStringView message, void* u1, void* u2)\n{\n"
     "\t(void)device;(void)u1;(void)u2;\n"
     + NATIVE +
     "\twin_recover_error(message.data, message.length);\n"
     "#endif\n"),
    ("\t\tdev_desc.uncapturedErrorCallbackInfo.callback = on_uncaptured_error;\n",
     "\t\tdev_desc.uncapturedErrorCallbackInfo.callback = on_uncaptured_error;\n"
     + NATIVE +
     "\t\tdev_desc.deviceLostCallbackInfo.mode = WGPUCallbackMode_AllowSpontaneous;\n"
     "\t\tdev_desc.deviceLostCallbackInfo.callback = win_recover_lost;\n"
     "#endif\n"),
    ("\t\twin_gpu_name(ctx->adapter);\n",
     "\t\twin_gpu_name(ctx->adapter);\n\t\twin_recover_adapter(ctx->adapter);\n"),
    ("\treturn wgpuCommandEncoderBeginRenderPass(e, d);\n}\n",
     "\textern void win_recover_pass(const char*);\n\twin_recover_pass(d->label.data);\n"
     "\treturn wgpuCommandEncoderBeginRenderPass(e, d);\n}\n"),
    ("\tif (!g_win_no_present) wgpuSurfacePresent(ctx->surface);\n",
     "\twin_recover_frame();\n\tif (!g_win_no_present) wgpuSurfacePresent(ctx->surface);\n"),
    ("\tif (ctx->device) wgpuDeviceRelease(ctx->device);\n",
     NATIVE + "\twin_recover_quit();   // letting the device go is not a reset\n#endif\n"
     "\tif (ctx->device) wgpuDeviceRelease(ctx->device);\n"),
]


def apply(text):
    for old, new in STEPS:
        n = text.count(old)
        assert n == 1, f"render_webgpu.c: {n} of {old[:60]!r}"
        text = text.replace(old, new)
    return text
