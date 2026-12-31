"""Write Windows versions of the few runtime files that need changes into build/win/patched. The bundle itself is not touched.
usage: python -I patch_win.py BUNDLE_DIR OUT_DIR"""
import sys, re, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
RT, OUT = pathlib.Path(sys.argv[1]) / "runtime", pathlib.Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
EM = "defined(__EMSCRIPTEN__)"; WIN = "(defined(__EMSCRIPTEN__) || defined(SWF_WINDOW))"
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import patch_logic, patch_speed, patch_gaps, patch_sound, patch_flight, patch_lowmem

def patch(rel, *steps):
    t = (RT / rel).read_text(encoding="utf-8")
    for old, new, count in steps:
        n = t.count(old)
        assert n == count, f"{rel}: expected {count} of {old[:60]!r}, found {n}"
        t = t.replace(old, new)
    t = patch_flight.apply(rel, patch_gaps.apply(rel, patch_speed.apply(pathlib.Path(rel).name, t)))
    if rel == "src/avm2/avm2_media.c": t = patch_sound.apply_media(t)
    if rel == "src/avm2/avm2_display.c": import patch_outline; t = patch_outline.apply(t)
    import patch_smooth; t = patch_smooth.apply(rel, t)
    import patch_place; t = patch_place.apply(rel, t)   # BBR_POPUPFIX
    import patch_wide; t = patch_wide.apply(rel, t)   # BBR_WIDE
    t = patch_lowmem.apply(rel, t)   # BBR_LOWMEM, BBR_MEMLOG
    import patch_wide_game; t = patch_wide_game.apply(rel, t)   # BBR_WIDE: the bison's run-off
    import patch_layer; t = patch_layer.apply(rel, t)   # BBR_LAYER
    import patch_lowgfx; t = patch_lowgfx.apply(rel, t)   # low_graphics
    import patch_bake, patch_paper; t = patch_paper.apply(rel, patch_bake.apply(rel, t))   # sharp_art (BBR_ART)
    import patch_rainbow; t = patch_rainbow.apply(rel, t)   # the rainbow as one ribbon (BBR_RIBBON)
    o = OUT / pathlib.Path(rel).name
    if not o.exists() or o.read_text(encoding="utf-8") != t: o.write_text(t, encoding="utf-8", newline="\n")

LIVE = f"#if {EM} && !defined(NO_GRAPHICS) && !defined(OFFSCREEN_RENDER)"
WALK = f"#if defined(OFFSCREEN_RENDER) || ({EM} && !defined(NO_GRAPHICS))"
WEB = f"#if {EM} && !defined(OFFSCREEN_RENDER)"
patch("src/avm2/avm2_display.c",
    (LIVE, LIVE.replace(EM, WIN), 3), (WALK, WALK.replace(EM, WIN), 2), (WEB, WEB.replace(EM, WIN), 2),
    ("EM_JS(void, avm2_live_cursor_js, (const char* name), {\n\tdocument.getElementById('canvas').style.cursor = UTF8ToString(name);\n});",
     "extern void avm2_live_cursor_js(const char* name);", 1),
    ("static Avm2Value do_get_x(Avm2Activation* act)\n{", (ROOT / "winport/intro.inc").read_text(encoding="utf-8") + (ROOT / "winport/state.inc").read_text(encoding="utf-8") + "static Avm2Value do_get_x(Avm2Activation* act)\n{", 1), ("\tif (context == NULL || !context->renderer_ok) return 0;\n\tavm2_render_walk(ctx);\n",
     "\tif (context == NULL) return 0;\n\tif (!context->renderer_ok) return getenv(\"BBR_NODRAW\") ? renderer_poll(ctx->app) : 0;\n\tavm2_render_walk(ctx);\n", 1), *patch_logic.DISPLAY)
patch("src/avm2/avm2_events.c", *patch_logic.EVENTS)
patch("src/avm2/avm2_gc.c", *patch_logic.GC)
patch("src/avm2/avm2_main.c", (LIVE, LIVE.replace(EM, WIN), 2), (WALK, WALK.replace(EM, WIN), 1), (WEB, WEB.replace(EM, WIN), 1),
    ("\t\t\tavm2_display_build_stage(ctx, root_class);\n", "\t\t\textern void bbr_intro_begin(Avm2Context*);\n\t\t\tavm2_display_build_stage(ctx, root_class);\n\t\t\tbbr_intro_begin(ctx);\n", 1),
    ("\t\t\t\tavm2_display_run_tick(ctx);\n", "\t\t\t\textern void bbr_intro_step(Avm2Context*);\n\t\t\t\tbbr_intro_step(ctx);\n\t\t\t\tavm2_display_run_tick(ctx);\n", 1))
patch("src/avm2/avm2_bitmap.c", (WALK, WALK.replace(EM, WIN), 1))
patch("src/avm2/avm2_ops.c")    # changed only by patch_speed
patch("src/avm2/avm2_globals.c")   # changed only by patch_gaps (links)
patch("src/amf_packet.c")       # changed only by patch_gaps (saves)

def declare(rel, text):   # calls that lack a prototype: fatal on 64-bit, harmless in the browser
    t = (RT / rel).read_text(encoding="utf-8")
    at = [m.end() for m in re.finditer(r"^#include [^\n]*\n", t[:t.index("{")], re.M)][-1]
    t = t[:at] + text + t[at:]
    o = OUT / pathlib.Path(rel).name
    if not o.exists() or o.read_text(encoding="utf-8") != t: o.write_text(t, encoding="utf-8", newline="\n")
declare("src/actionmodern/action.c", "extern int ng_find_textfield(size_t char_id);\n")
declare("src/avm2/avm2_object.c", """extern int avm2_xml_next_enumerant(Avm2Object* obj, uint32_t cur, uint32_t* out);
extern int avm2_xml_enumerant_name(Avm2Context* ctx, Avm2Object* obj, uint32_t idx, Avm2Value* out);
extern int avm2_xml_enumerant_value(Avm2Context* ctx, Avm2Object* obj, uint32_t idx, Avm2Value* out);
""")

# Sounds inside the game's extra files (tools/gen_movies.py) go into the mixer at start, like the main file's.
patch("src/avm2/avm2_media.c",
    ("\tif (avm2_generated_sound_count == 0) return;\n\tif (ctx->app->audio_ctx == NULL) audio_init(ctx->app);",
     """\tif (ctx->app->audio_ctx == NULL) audio_init(ctx->app);
\tfor (int m = 0; getMovieEntryAt(m) != NULL; m++)
\t{
\t\tconst Avm2MovieTables* t = (const Avm2MovieTables*) getMovieEntryAt(m)->avm2_tables;
\t\tfor (uint32_t i = 0; t != NULL && i < t->sound_count; i++)
\t\t{
\t\t\tconst Avm2SoundData* sd = &t->sounds[i];
\t\t\tif (sd->data != NULL && sd->data_len != 0)
\t\t\t\taudio_define_sound(ctx->app, sd->char_id, sd->format, sd->rate, sd->sample_size,
\t\t\t\t                   sd->stereo, sd->sample_count, sd->data, sd->data_len);
\t\t}
\t}""", 1))

# The browser mixes on the game's own thread; here the sound card asks from another one, so every
# entry to the mixer holds a lock (winport/win_audio.c) until it returns.
a = (RT / "src/audio/audio.c").read_text(encoding="utf-8")
for name in ("audio_define_sound", "audio_start_sound", "audio_stop_all_sounds", "audio_stream_head", "audio_stream_block",
             "audio_mix", "audio_shutdown", "audio_start_sound_ex", "audio_channel_active", "audio_channel_stop",
             "audio_channel_set_gains", "audio_channel_position_ms", "audio_set_master_volume"):
    a, n = re.subn(rf"(?m)^(?:void|int|double) {name}\([^;{{]*?\)\n\{{\n", lambda m: m[0] + "\tBBR_AUDIO_LOCK;\n", a)
    assert n == 1, f"audio.c: {n} of {name}"
a = ("int bbr_audio_lock(void);\nvoid bbr_audio_unlock(int*);\n"
     "#define BBR_AUDIO_LOCK __attribute__((cleanup(bbr_audio_unlock))) int bbr_held = bbr_audio_lock()\n") + a
a = patch_sound.apply_volume(patch_sound.apply(a))
a = patch_lowmem.apply("audio.c", a)
o = OUT / "audio.c"
if not o.exists() or o.read_text(encoding="utf-8") != a: o.write_text(a, encoding="utf-8", newline="\n")

r = (RT / "src/rendering/render_webgpu.c").read_text(encoding="utf-8")
poll = r[r.index("\tSDL_Event event;\n"):r.index("// render_webgpu_set_background\n")]
poll = poll[:poll.index("\treturn 0;\n#endif")]
wait = "\tWGPUFutureWaitInfo wait_info = {0};\n\twait_info.future = future;\n\twgpuInstanceWaitAny(ctx->instance, 1, &wait_info, UINT64_MAX);\n"
a = r.index(wait); b = r.index(wait, a + 1)
def waiter(what): return ("\t(void)future;\n\tfor (int i = 0; ctx->%s == NULL && i < 1000; i++) { wgpuInstanceProcessEvents(ctx->instance); if (ctx->%s == NULL) SDL_Delay(10); }\n"
    "\tif (ctx->%s == NULL) win_fatal(\"This PC's graphics card or driver could not be started.\");\n") % (what, what, what)
r2 = r[:a] + waiter("adapter") + r[a+len(wait):b] + waiter("device") + r[b+len(wait):]
steps = [
 ("\t\twgpuSurfaceGetCurrentTexture(ctx->surface, &surf_tex);\n\t\tif", "\t\tconst double t_wait = emscripten_get_now();\n\t\twgpuSurfaceGetCurrentTexture(ctx->surface, &surf_tex);\n\t\twin_wait_ms += emscripten_get_now() - t_wait;\n\t\tif"),
 ("\tsurf_config.presentMode = WGPUPresentMode_Fifo;\n", "\tsurf_config.presentMode = getenv(\"BBR_VSYNC\") && getenv(\"BBR_VSYNC\")[0] == '0' ? WGPUPresentMode_Immediate : WGPUPresentMode_Fifo;\n"),
 ("\t\trequest_adapter_sync(ctx, &opts);\n", """\t\tconst char* gpu = getenv("BBR_GPU");   // vulkan or dx12: try the other driver
\t\tif (gpu != NULL) opts.backendType = !strcmp(gpu, "vulkan") ? WGPUBackendType_Vulkan : WGPUBackendType_D3D12;
\t\tif (gpu != NULL && !strcmp(gpu, "gl")) opts.backendType = WGPUBackendType_OpenGL;
\t\tif (gpu != NULL && !strcmp(gpu, "warp")) opts.forceFallbackAdapter = 1;   // graphics done by the processor
\t\twin_dred_start();
\t\trequest_adapter_sync(ctx, &opts);
\t\twin_gpu_name(ctx->adapter);
"""),
 ("\tWGPUCommandBuffer cmd = wgpuCommandEncoderFinish(ctx->encoder, &cmd_desc);\n", "\twin_dump_copy(ctx);\n\twin_gl_show(ctx);\n\tconst double t_submit = emscripten_get_now();\n\tWGPUCommandBuffer cmd = wgpuCommandEncoderFinish(ctx->encoder, &cmd_desc);\n"),
 ("\twgpuQueueSubmit(ctx->queue, 1, &cmd);\n\tdyn_vtx_destroy_old();\n", "\twgpuQueueSubmit(ctx->queue, 1, &cmd);\n\twin_submit_ms += emscripten_get_now() - t_submit;\n\twin_dump_write(ctx);\n\tdyn_vtx_destroy_old();\n"),
 (poll, "\textern int win_poll(SWFAppContext* app);\n\treturn win_poll(app_context);\n"),
 ("\tif (!SDL_Init(SDL_INIT_VIDEO))\n", "\tSDL_SetHint(SDL_HINT_MOUSE_FOCUS_CLICKTHROUGH, \"1\");   // the click that brings the window back counts in the game too\n\tif (!SDL_Init(SDL_INIT_VIDEO))\n"),
 ('SDL_CreateWindow("TestSWFRecompiled", ctx->width, ctx->height,\n\t                               SDL_WINDOW_RESIZABLE)',
  'SDL_CreateWindow("Burrito Bison Revenge", ctx->width, ctx->height, getenv("BBR_PAINT") ? SDL_WINDOW_HIDDEN : 0)'),
 ("\t\tctx->surface_view = wgpuTextureCreateView(surf_tex.texture, NULL);\n", "\t\twin_gl_begin(ctx, &surf_tex);\n\t\tctx->surface_view = wgpuTextureCreateView(surf_tex.texture, NULL);\n"),
 ("\twgpuSurfaceConfigure(ctx->surface, &surf_config);\n", "\tif (g_win_gl) surf_config.usage = WGPUTextureUsage_RenderAttachment;\n\twgpuSurfaceConfigure(ctx->surface, &surf_config);\n\tg_win_surf = surf_config;\n"),
 ('\t\t\tfprintf(stderr, "Failed to get surface texture\\n");\n\t\t\treturn;\n', "\t\t\twin_surface_again(ctx, &surf_tex);\n"),
 ("\twgpuSurfacePresent(ctx->surface);\n",
  "\tif (!g_win_no_present) wgpuSurfacePresent(ctx->surface);\n\tif (ctx->main_color_texture != g_win_spare && ctx->main_color_texture != NULL) wgpuTextureRelease(ctx->main_color_texture);\n\tctx->main_color_texture = NULL;\n\tif (g_gl_screen != NULL) wgpuTextureRelease(g_gl_screen);\n\tg_gl_screen = NULL;\n\tg_win_no_present = 0;\n"),
 ("\tWGPUShaderModule module = wgpuDeviceCreateShaderModule(device, &desc);\n", """\t// OpenGL cannot read one texture through two samplers: the unsmoothed bitmaps take their texel by hand
\textern int g_win_gl;
\tchar* gl = NULL;
\tif (g_win_gl && (gl = strdup(wgsl)) != NULL)
\t{
\t\tfor (char* at = gl; (at = strstr(at, ", bitmap_samp, uv, layer, 0.0)")) != NULL; )
\t\t{
\t\t\tchar* from = at; while (from > gl && strncmp(from, "textureSampleLevel(", 19)) from--;
\t\t\tchar* end = strchr(at, ')') + 1;
\t\t\tchar* pool = strstr(from, "bitmap_pool");
\t\t\tif (pool == NULL || pool >= at) { at = end; continue; }
\t\t\tchar call[64]; int n = snprintf(call, sizeof(call), "bitmap_nearest_clamp(%du, uv, layer)", atoi(pool + 11));
\t\t\tif (n < 0 || (size_t)n >= sizeof(call) || n > end - from) { at = end; continue; }
\t\t\tmemset(from, ' ', (size_t)(end - from)); memcpy(from, call, (size_t) n); at = end;
\t\t}
\t\t// nor a texture read at an unsigned level: the pool reads pass it as i32
\t\tfor (char* at = gl; (at = strstr(at, "{ return textureLoad(bitmap_pool")) != NULL; at++)
\t\t{
\t\t\tchar* end = strchr(at, '}');
\t\t\tif (!end) break;
\t\t\tend++;
\t\t\tif (strncmp(end - 13, "layer, lv); }", 13)) continue;
\t\t\tchar line[80]; int n = snprintf(line, sizeof(line), "{return textureLoad(bitmap_pool%d,ij,layer,i32(lv));}", atoi(at + 32));
\t\t\tif (n > 0 && (size_t)n < sizeof(line) && n <= end - at) { memset(at, ' ', (size_t)(end - at)); memcpy(at, line, (size_t) n); }
\t\t}
\t\twgsl_src.code.data = gl;
\t}
\tWGPUShaderModule module = wgpuDeviceCreateShaderModule(device, &desc);
\tfree(gl);
"""),
 # OpenGL: one layer makes a plain 2D texture, six square ones a cube; the shader wants an array
 ("\ttex_desc.size = (WGPUExtent3D){w, h, layers};\n",
  "\textern int g_win_gl;\n\tu32 deep = layers;   // p->layers stays: the extra one is never used\n\tif (g_win_gl && (deep < 2 || (w == h && deep % 6 == 0))) deep++;\n\ttex_desc.size = (WGPUExtent3D){w, h, deep};\n"),
 ("\tview_desc.arrayLayerCount = layers;\n", "\tview_desc.arrayLayerCount = deep;\n"),
 ("static void request_adapter_sync(",'''#include <emscripten.h>
extern double win_wait_ms, win_submit_ms;
// a hang ends in a panic inside the next wgpu call, so the record is read around those calls
extern void win_dred_start(void), win_dred_device(void), win_dred_check(void);
#define wgpuQueueSubmit(...) (win_dred_device(), wgpuQueueSubmit(__VA_ARGS__), win_dred_check())
#define wgpuCommandEncoderFinish(...) (win_dred_check(), wgpuCommandEncoderFinish(__VA_ARGS__))
#define wgpuSurfaceGetCurrentTexture(...) (win_dred_check(), wgpuSurfaceGetCurrentTexture(__VA_ARGS__), win_dred_check())
#define wgpuSurfacePresent(...) (wgpuSurfacePresent(__VA_ARGS__), win_dred_check())
#define wgpuTextureRelease(...) (win_dred_check(), wgpuTextureRelease(__VA_ARGS__))
#define wgpuTextureViewRelease(...) (win_dred_check(), wgpuTextureViewRelease(__VA_ARGS__))
extern int g_win_gl;   // winport/win_platform.c
static int g_win_vulkan;
static void win_gpu_name(WGPUAdapter a)
{
	WGPUAdapterInfo i = {0};
	wgpuAdapterGetInfo(a, &i);
	g_win_gl = i.backendType == WGPUBackendType_OpenGL; { extern void win_window_gl(void); if (g_win_gl) win_window_gl(); }
	g_win_vulkan = i.backendType == WGPUBackendType_Vulkan;
	fprintf(stderr, "graphics: %.*s, %s\\n", (int) i.device.length, i.device.data ? i.device.data : "", i.backendType == WGPUBackendType_Vulkan ? "Vulkan" : i.backendType == WGPUBackendType_D3D12 ? "DirectX 12" : g_win_gl ? "OpenGL" : "other");
	wgpuAdapterInfoFreeMembers(i);
}
// A minimized or resized window can have no picture to draw into: set the surface up
// again, and if that does not help draw this frame into a spare picture nobody sees.
static WGPUSurfaceConfiguration g_win_surf;
static WGPUTexture g_win_spare;
static int g_win_no_present;
static void win_surface_again(WebGPURenderContext* ctx, WGPUSurfaceTexture* st)
{
	if (st->texture != NULL) wgpuTextureRelease(st->texture);
	wgpuSurfaceConfigure(ctx->surface, &g_win_surf);
	memset(st, 0, sizeof(*st));
	wgpuSurfaceGetCurrentTexture(ctx->surface, st);
	if (st->texture != NULL && (st->status == WGPUSurfaceGetCurrentTextureStatus_SuccessOptimal
	    || st->status == WGPUSurfaceGetCurrentTextureStatus_SuccessSuboptimal)) return;
	if (st->texture != NULL) wgpuTextureRelease(st->texture);
	if (g_win_spare == NULL)
	{
		WGPUTextureDescriptor d = {0};
		d.dimension = WGPUTextureDimension_2D;
		d.size = (WGPUExtent3D){g_win_surf.width, g_win_surf.height, 1};
		d.format = g_win_surf.format; d.usage = g_win_surf.usage;
		d.mipLevelCount = 1; d.sampleCount = 1;
		g_win_spare = wgpuDeviceCreateTexture(ctx->device, &d);
	}
	st->texture = g_win_spare;
	g_win_no_present = 1;
}

// OpenGL: the window can only be drawn into, not copied from, and blend modes and glow copy
// from the frame. So the frame is made in a texture of ours and drawn to the window last.
static WGPUTexture g_gl_frame, g_gl_screen;
static WGPURenderPipeline g_gl_pipe;
static void win_gl_begin(WebGPURenderContext* ctx, WGPUSurfaceTexture* st)
{
	if (!g_win_gl) return;
	if (g_gl_frame != NULL && (wgpuTextureGetWidth(g_gl_frame) != g_win_surf.width || wgpuTextureGetHeight(g_gl_frame) != g_win_surf.height))
	{ (wgpuTextureRelease)(g_gl_frame); g_gl_frame = NULL; }
	if (g_gl_frame == NULL)
	{
		WGPUTextureDescriptor d = {0};
		d.dimension = WGPUTextureDimension_2D;
		d.size = (WGPUExtent3D){g_win_surf.width, g_win_surf.height, 1};
		d.format = g_win_surf.format;
		d.usage = WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_CopySrc | WGPUTextureUsage_TextureBinding;
		d.mipLevelCount = 1; d.sampleCount = 1;
		g_gl_frame = (wgpuDeviceCreateTexture)(ctx->device, &d);
	}
	g_gl_screen = g_win_no_present ? NULL : st->texture;
	wgpuTextureAddRef(g_gl_frame);   // the frame's end lets go of what it drew into
	st->texture = g_gl_frame;
}
static void win_gl_show(WebGPURenderContext* ctx)
{
	extern int win_gl_direct(void);   // winport/win_platform.c: wgpuSurfacePresent reads our texture itself
	if (g_gl_screen == NULL || win_gl_direct()) return;
	if (g_gl_pipe == NULL)
	{
		WGPUShaderSourceWGSL code = {0};
		code.chain.sType = WGPUSType_ShaderSourceWGSL;
		code.code = (WGPUStringView){
			"@group(0) @binding(0) var src: texture_2d<f32>;"
			"@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {"
			" return vec4f(f32((i << 1u) & 2u) * 2.0 - 1.0, 1.0 - f32(i & 2u) * 2.0, 0.0, 1.0); }"
			"@fragment fn fs(@builtin(position) p: vec4f) -> @location(0) vec4f { return textureLoad(src, vec2i(p.xy), 0); }",
			WGPU_STRLEN};
		WGPUShaderModuleDescriptor md = {0};
		md.nextInChain = &code.chain;
		WGPUShaderModule m = (wgpuDeviceCreateShaderModule)(ctx->device, &md);
		WGPUColorTargetState to = {0};
		to.format = g_win_surf.format; to.writeMask = WGPUColorWriteMask_All;
		WGPUFragmentState fs = {0};
		fs.module = m; fs.entryPoint = (WGPUStringView){"fs", 2}; fs.targetCount = 1; fs.targets = &to;
		WGPURenderPipelineDescriptor pd = {0};
		pd.vertex.module = m; pd.vertex.entryPoint = (WGPUStringView){"vs", 2};
		pd.primitive.topology = WGPUPrimitiveTopology_TriangleList;
		pd.multisample.count = 1; pd.multisample.mask = ~0u;
		pd.fragment = &fs;
		g_gl_pipe = (wgpuDeviceCreateRenderPipeline)(ctx->device, &pd);
		(wgpuShaderModuleRelease)(m);
	}
	static WGPUTexture bound;   // what group reads; held, so that its address cannot come back as another texture
	static WGPUBindGroup group;
	if (bound != g_gl_frame)
	{
		if (group != NULL) (wgpuBindGroupRelease)(group);
		if (bound != NULL) (wgpuTextureRelease)(bound);
		bound = g_gl_frame;
		wgpuTextureAddRef(bound);
		WGPUTextureView from = (wgpuTextureCreateView)(bound, NULL);
		WGPUBindGroupLayout layout = (wgpuRenderPipelineGetBindGroupLayout)(g_gl_pipe, 0);
		WGPUBindGroupEntry e = {0};
		e.textureView = from;
		WGPUBindGroupDescriptor bd = {0};
		bd.layout = layout; bd.entryCount = 1; bd.entries = &e;
		group = (wgpuDeviceCreateBindGroup)(ctx->device, &bd);
		(wgpuBindGroupLayoutRelease)(layout);
		(wgpuTextureViewRelease)(from);
	}
	WGPUTextureView to = (wgpuTextureCreateView)(g_gl_screen, NULL);
	WGPURenderPassColorAttachment c = {0};
	c.view = to; c.depthSlice = WGPU_DEPTH_SLICE_UNDEFINED;
	c.loadOp = WGPULoadOp_Clear; c.storeOp = WGPUStoreOp_Store;
	WGPURenderPassDescriptor rd = {0};
	rd.colorAttachmentCount = 1; rd.colorAttachments = &c;
	WGPURenderPassEncoder p = (wgpuCommandEncoderBeginRenderPass)(ctx->encoder, &rd);
	(wgpuRenderPassEncoderSetPipeline)(p, g_gl_pipe);
	(wgpuRenderPassEncoderSetBindGroup)(p, 0, group, 0, NULL);
	(wgpuRenderPassEncoderDraw)(p, 3, 1, 0, 0);
	(wgpuRenderPassEncoderEnd)(p);
	(wgpuRenderPassEncoderRelease)(p);
	(wgpuTextureViewRelease)(to);
}

// BBR_DUMP=<n> BBR_DUMP_DIR=<folder>: every n-th frame is also written there, as width, height,
// 1 if blue comes first, then the rows. For picture tests while the screen is locked.
static WGPUBuffer g_dump_buf;
static u32 g_dump_frame, g_dump_due, g_dump_w, g_dump_h;
static void win_dump_copy(WebGPURenderContext* ctx)
{
	static int every = -1;
	if (every < 0) { const char* e = getenv("BBR_DUMP"); every = e != NULL && getenv("BBR_DUMP_DIR") != NULL ? atoi(e) : 0; }
	if (every <= 0 || ++g_dump_frame % (u32) every || ctx->main_color_texture == NULL || g_win_no_present) return;
	g_dump_w = g_win_surf.width; g_dump_h = g_win_surf.height;
	const u32 row = (g_dump_w * 4 + 255) & ~255u;
	WGPUBufferDescriptor bd = {0};
	bd.usage = WGPUBufferUsage_CopyDst | WGPUBufferUsage_MapRead; bd.size = (uint64_t) row * g_dump_h;
	g_dump_buf = (wgpuDeviceCreateBuffer)(ctx->device, &bd);
	WGPUTexelCopyTextureInfo src = {0};
	src.texture = ctx->main_color_texture; src.aspect = WGPUTextureAspect_All;
	WGPUTexelCopyBufferInfo dst = {0};
	dst.buffer = g_dump_buf; dst.layout.bytesPerRow = row; dst.layout.rowsPerImage = g_dump_h;
	WGPUExtent3D size = {g_dump_w, g_dump_h, 1};
	(wgpuCommandEncoderCopyTextureToBuffer)(ctx->encoder, &src, &dst, &size);
	g_dump_due = g_dump_frame;
}
static void win_dump_mapped(WGPUMapAsyncStatus st, WGPUStringView m, void* done, void* unused)
{
	(void) m; (void) unused;
	*(int*) done = st == WGPUMapAsyncStatus_Success ? 1 : -1;
}
static void win_dump_write(WebGPURenderContext* ctx)
{
	if (!g_dump_due) return;
	const u32 row = (g_dump_w * 4 + 255) & ~255u;
	int done = 0;
	WGPUBufferMapCallbackInfo cb = {0};
	cb.mode = WGPUCallbackMode_AllowSpontaneous; cb.callback = win_dump_mapped; cb.userdata1 = &done;
	wgpuBufferMapAsync(g_dump_buf, WGPUMapMode_Read, 0, (size_t) row * g_dump_h, cb);
	while (!done) wgpuDevicePoll(ctx->device, 1, NULL);
	if (done == 1)
	{
		const u8* px = wgpuBufferGetConstMappedRange(g_dump_buf, 0, (size_t) row * g_dump_h);
		char path[600];
		const int n = snprintf(path, sizeof(path), "%s/%05u.raw", getenv("BBR_DUMP_DIR"), (unsigned) g_dump_due);
		FILE* f = px && n > 0 && (size_t)n < sizeof(path) ? fopen(path, "wbx") : NULL;
		if (f != NULL && px != NULL)
		{
			const u32 head[3] = { g_dump_w, g_dump_h, g_win_surf.format == WGPUTextureFormat_BGRA8Unorm || g_win_surf.format == WGPUTextureFormat_BGRA8UnormSrgb };
			fwrite(head, 4, 3, f);
			for (u32 y = 0; y < g_dump_h; y++) fwrite(px + (size_t) y * row, 4, g_dump_w, f);
		}
		if (f != NULL) fclose(f);
		wgpuBufferUnmap(g_dump_buf);
	}
	(wgpuBufferRelease)(g_dump_buf);
	g_dump_due = 0;
}

static void request_adapter_sync('''),
]
for old, new in steps:
    assert r2.count(old) == 1, f"render_webgpu.c: {r2.count(old)} of {old[:60]!r}"
    r2 = r2.replace(old, new)
import patch_draw
r2 = patch_draw.apply(r2)
import patch_warm; r2 = patch_warm.apply(r2)
import patch_heavy; r2 = patch_heavy.apply(r2)
import patch_scan; r2 = patch_scan.apply(r2)
import patch_spread; r2 = patch_spread.apply(r2)
import patch_recover; r2 = patch_recover.apply(r2)
import patch_keep; r2 = patch_keep.apply(r2)
# BBR_NODRAW=1: no graphics device at all (every renderer call returns at its renderer_ok check).
at = r2.index("\twgpuCreateInstance(&inst_desc);") if "\twgpuCreateInstance(&inst_desc);" in r2 else r2.index("\tWGPUInstanceDescriptor inst_desc = {0};\n")
r2 = r2[:at] + "\tif (getenv(\"BBR_NODRAW\") != NULL) { SDL_HideWindow(ctx->window); return; }\n" + r2[at:]
# Ways of handing work to the graphics card, to find one its driver does not hang on:
# BBR_SPLIT=1 sends each pass on its own, =2 also waits for it; BBR_WAIT=1 waits for each frame.
HAND = [
 ("static WGPURenderPassEncoder rp_begin(WGPUCommandEncoder e, const WGPURenderPassDescriptor* d)\n{\n",
  '''#include <webgpu/wgpu.h>
static WGPUDevice g_hand_dev;
static WGPUQueue g_hand_queue;
static int hand_env(const char* name) { const char* e = getenv(name); return e ? atoi(e) : 0; }
static void hand_send(WGPUCommandEncoder e, int wait)
{
	WGPUCommandBuffer c = wgpuCommandEncoderFinish(e, NULL);
	wgpuCommandEncoderRelease(e);
	wgpuQueueSubmit(g_hand_queue, 1, &c);
	wgpuCommandBufferRelease(c);
	if (wait) wgpuDevicePoll(g_hand_dev, 1, NULL);
}
static WGPURenderPassEncoder rp_begin(WGPUCommandEncoder* at, const WGPURenderPassDescriptor* d)
{
	static int split = -1;
	if (split < 0) split = hand_env("BBR_SPLIT");
	if (split && g_hand_dev != NULL)
	{
		if (*at == g_side.enc)
		{
			hand_send(*at, split == 2);
			*at = g_side.enc = wgpuDeviceCreateCommandEncoder(g_hand_dev, NULL);
		}
		else
		{
			if (g_side.enc != NULL) { hand_send(g_side.enc, split == 2); g_side.enc = NULL; }   // layers first
			hand_send(*at, split == 2);
			*at = wgpuDeviceCreateCommandEncoder(g_hand_dev, NULL);
		}
	}
	WGPUCommandEncoder e = *at;
'''),
 ("#define wgpuCommandEncoderBeginRenderPass(e, d) rp_begin(e, d)\n", "#define wgpuCommandEncoderBeginRenderPass(e, d) rp_begin(&(e), d)\n"),
 ("\tctx->encoder = wgpuDeviceCreateCommandEncoder(ctx->device, &enc_desc);\n",
  "\tctx->encoder = wgpuDeviceCreateCommandEncoder(ctx->device, &enc_desc);\n\tg_hand_dev = ctx->device; g_hand_queue = ctx->queue;\n"),
 ("\twgpuQueueSubmit(ctx->queue, cmd_n, cmds);\n",
  "\tconst unsigned crash_id = win_crash_sending();\n\twgpuQueueSubmit(ctx->queue, cmd_n, cmds);\n"
  "\tWGPUQueueWorkDoneCallbackInfo crash_done = {0};\n\tcrash_done.mode = WGPUCallbackMode_AllowSpontaneous;\n"
  "\tcrash_done.callback = crash_frame_done; crash_done.userdata1 = (void*)(uintptr_t)crash_id;\n"
  "\twgpuQueueOnSubmittedWorkDone(ctx->queue, crash_done);\n\twin_crash_sent();\n"
  "\tif (hand_env(\"BBR_WAIT\")) wgpuDevicePoll(ctx->device, 1, NULL);\n"),
]
for old, new in HAND:
    assert r2.count(old) == 1, f"render_webgpu.c: {r2.count(old)} of {old[:60]!r}"
    r2 = r2.replace(old, new)
import patch_once; r2 = patch_once.apply(r2)
import patch_mem; r2 = patch_mem.apply(r2)
import patch_outline; r2 = patch_outline.apply(r2)
import patch_scale; r2 = patch_scale.apply(r2)
import patch_scramble; r2 = patch_scramble.apply(r2)
import patch_freeze; r2 = patch_freeze.apply(r2)
# Binding 5 (the scan's bands) is the whole vertex buffer, but only the dynamic part behind the static shapes is
# ever read through it, and with the shapes it is over the 128 MB OpenGL here binds. Where it does not fit, the
# binding starts at the dynamic part and the two readers count from there. Elsewhere nothing changes.
BIND = [
 ("static WGPUShaderModule create_shader(WGPUDevice device, const char* wgsl,",
  """static u32 g_bind_skip;   // vertices binding 5 leaves out at the start of the vertex buffer; 0 = none
// The band readers hold places in the whole buffer: take g_bind_skip off. NULL = nothing to change.
static char* bind_skip_wgsl(const char* wgsl)
{
	if (!g_bind_skip || strstr(wgsl, "var<storage, read> hqd") == NULL) return NULL;
	char less[16];
	const size_t n = (size_t) snprintf(less, sizeof(less), "-%uu", g_bind_skip);
	size_t hits = 0;
	for (const char* p = wgsl; (p = strstr(p, "in.style.y")) != NULL; p += 10) hits++;
	char* out = (char*) malloc(strlen(wgsl) + hits * n + 1);
	if (out == NULL) { fprintf(stderr, "graphics: no memory for a shader\\n"); exit(1); }
	char* o = out;
	for (const char* p = wgsl; *p != '\\0'; )
	{
		if (strncmp(p, "in.style.y", 10) == 0 && p - wgsl >= 4 && (strncmp(p - 4, "hqd[", 4) == 0 || strncmp(p - 4, "i32(", 4) == 0))
		{ memcpy(o, p, 10); o += 10; p += 10; memcpy(o, less, n); o += n; }
		else *o++ = *p++;
	}
	*o = '\\0';
	return out;
}

static WGPUShaderModule create_shader(WGPUDevice device, const char* wgsl,"""),
 ("\tWGPUShaderSourceWGSL wgsl_src = {0};\n",
  "\tchar* rel = bind_skip_wgsl(wgsl);\n\tif (rel != NULL) wgsl = rel;\n\tWGPUShaderSourceWGSL wgsl_src = {0};\n"),
 ("\tfree(gl);\n", "\tfree(gl);\n\tfree(rel);\n"),
 ("\t\tctx->dynamic_vertex_base = orig_verts;\n",
  """		ctx->dynamic_vertex_base = orig_verts;
		WGPULimits bind_limits = WGPU_LIMITS_INIT;
		g_bind_skip = 0;
		if (edge_scan_on() && wgpuDeviceGetLimits(ctx->device, &bind_limits) == WGPUStatus_Success
		    && ctx->shape_data_size + (uint64_t) dyn_vtx_limit * 16 > bind_limits.maxStorageBufferBindingSize)
			g_bind_skip = orig_verts & ~15u;   // 256 bytes: the coarsest step a binding's start may need
"""),
 ("\tbg0_entries[5].size = wgpuBufferGetSize(ctx->vertex_buffer);\n",
  "\tbg0_entries[5].offset = (uint64_t) g_bind_skip * 16;\n\tbg0_entries[5].size = wgpuBufferGetSize(ctx->vertex_buffer) - bg0_entries[5].offset;\n"),
 # the scene's shader reads by instance number, and it uses no vertex buffer: start that lower
 ("wgpuRenderPassEncoderDraw(pass, 6, m, 0, (u32) at);", "wgpuRenderPassEncoderDraw(pass, 6, m, 0, (u32) at - g_bind_skip);"),
]
for old, new in BIND:
    assert r2.count(old) == 1, f"render_webgpu.c: {r2.count(old)} of {old[:60]!r}"
    r2 = r2.replace(old, new)
# a new way of reading the bands would have to be moved too
new_read = re.search(r"\bhqd\[(?!in\.style\.y|row \+ s\]|tab \+ s\]|in\.v_band\.w \+ s\])[^\]\n]*\]", r2)
assert new_read is None, f"render_webgpu.c: binding 5 is read at {new_read[0]!r}: see BIND"
patch("src/avm2/avm2_cpu_raster.c", *patch_draw.RASTER)
import patch_menu_prof; patch_menu_prof.apply(OUT)
r2 = patch_lowmem.apply("render_webgpu.c", r2)
import patch_freezefix; r2 = patch_freezefix.apply("render_webgpu.c", r2)   # BBR_FREEZEFIX
import patch_lowgfx; r2 = patch_lowgfx.apply("render_webgpu.c", r2)   # low_graphics
import patch_wide; r2 = patch_wide.apply("render_webgpu.c", r2)   # BBR_WIDE: the sides
import patch_small, patch_blur, patch_hidden, patch_cpu, patch_sprites   # the swarm of Dec 30
for swarm in (patch_cpu, patch_hidden, patch_blur, patch_small, patch_sprites): r2 = swarm.apply(r2)
import patch_time; r2 = patch_time.apply(r2)   # BBR_TIME: how long the chip takes
import patch_paper; r2 = patch_paper.apply("render_webgpu.c", r2)   # sharp_art (BBR_ART)
import patch_bands; r2 = patch_bands.apply(r2)   # no line read outside its own band
r2 = "#include <SDL3/SDL.h>\n" + r2   # before the runtime renames memcpy
o = OUT / "render_webgpu.c"
if not o.exists() or o.read_text(encoding="utf-8") != r2: o.write_text(r2, encoding="utf-8", newline="\n")
print("patched:", ", ".join(sorted(p.name for p in OUT.glob("*.c"))))
