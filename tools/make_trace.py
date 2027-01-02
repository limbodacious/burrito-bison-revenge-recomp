"""Build the test program that names the drawing step a freeze stops on: build/win/lunch/trace3. Copies only; the game's own files stay.
usage: python -I tools/make_trace.py
Switches: BBR_CRUMB=1 name it, BBR_CRUMB_WAIT=1 time each piece, BBR_NOBG=1 / BBR_ONLYBG=1 scenery off / alone, BBR_CRUMB_TEST=<frame> pretend."""
import os, pathlib, re, shutil, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import guard
ROOT = guard.ROOT; WIN = ROOT/"build/win"; SRC = WIN/"lunch/src3"; OUT = WIN/"lunch/trace3"
def swap(s, old, new, n=1):
    assert s.count(old) == n, f"{s.count(old)} places, wanted {n}: {old[:80]}"
    return s.replace(old, new)
def renderer(s):
    s = swap(s, "#include <webgpu/wgpu.h>\n", """#include <webgpu/wgpu.h>
extern int crumb_on, crumb_cut(void), crumb_start(void); extern void crumb_pipe(void*, const char*), crumb_draw(unsigned, void*, int), crumb_tex(unsigned), crumb_new_tex(const WGPUTextureDescriptor*), crumb_frame(void);
extern void crumb_submit(WGPUDevice, WGPUQueue, size_t, const WGPUCommandBuffer*), crumb_one(WGPUQueue, const WGPUCommandBuffer*, const char*);
""")
    s = swap(s, "	bbr_spread_drawn += (uint64_t) n * instances;\n", "	bbr_spread_drawn += (uint64_t) n * instances;\n	{ extern void crumb_draw(unsigned, void*, int); if (p == TAPE_PASS) crumb_note(n * instances, g_rp.pipe); else crumb_draw(n * instances, g_rp.pipe, p != crumb_stage); }\n")
    s = swap(s, "static void rp_draw(WGPURenderPassEncoder p,", "static WGPURenderPassEncoder crumb_stage;   // the picture's own pass\nstatic void rp_draw(WGPURenderPassEncoder p,")
    s = swap(s, "	return tape_begin(e, d);\n", """	WGPURenderPassEncoder crumb_p = tape_begin(e, d);
	if (d->label.data != NULL && (!strcmp(d->label.data, "render_pass") || !strcmp(d->label.data, "spread_pass") || !strcmp(d->label.data, "resume_pass"))) crumb_stage = crumb_p;
	return crumb_p;
""")
    # every painted glow, blur and shadow step is sent on its own, with the names of what it draws
    s = swap(s, "TAPE_DRAW, TAPE_COPY };", "TAPE_DRAW, TAPE_COPY, TAPE_NOTE };")
    s = swap(s, "static void tape_release(WGPURenderPassEncoder p)", """typedef struct { const char* name; void* pipe; int bg; } CrumbNote;   // fits the tape's own room
extern int crumb_on; extern const char* crumb_who(int*); extern void crumb_list(const CrumbNote*, unsigned), crumb_pass(WGPUDevice, WGPUQueue, WGPUCommandBuffer, const char*, unsigned, unsigned);
static WebGPURenderContext* crumb_ctx;
static void crumb_note(u32 corners, void* pipe)
{
	if (crumb_on <= 0) return;
	CrumbNote c = { 0 }; c.name = crumb_who(&c.bg); c.pipe = pipe;
	_Static_assert(sizeof(c) <= sizeof(((TapeOp*) 0)->f), "note too big");
	memcpy(tape_add(TAPE_NOTE, corners)->f, &c, sizeof(c));
}
static void tape_release(WGPURenderPassEncoder p)""")
    a, b = s.index("// Plays [from, to) into e"), s.index("static void tape_clear(void)")
    s = s[:a] + "static int hand_env(const char*);\n" + (ROOT/"tools/crumb_tape.inc").read_text(encoding="utf-8") + s[b:]
    s = swap(s, "			tape_play(enc, s->op, s->op_end);\n", "			crumb_ctx = ctx; enc = tape_play(enc, s->op, s->op_end);\n")
    s, n = re.subn(r"(\S+) = wgpuDeviceCreateRenderPipeline\(ctx->device, &(\w+)\);", lambda m: f'{m[0]} crumb_pipe({m[1].lstrip("*")}, "{m[1].split("->")[-1]}");' if m[1] != "pl" else m[0], s)
    assert n > 25, n
    s = swap(s, "#define wgpuDeviceCreateTexture(d, x) keep_new_tex(d, x)", "#define wgpuDeviceCreateTexture(d, x) (crumb_new_tex(x), keep_new_tex(d, x))")
    s = swap(s, "do { keep_picture(t, p, n, l, e);", "do { crumb_tex(n); keep_picture(t, p, n, l, e);")
    s = swap(s, "	wgpuQueueSubmit(ctx->queue, cmd_n, cmds);", "	crumb_submit(ctx->device, ctx->queue, cmd_n, cmds); crumb_frame();")
    s = swap(s, "	wgpuQueueSubmit(ctx->queue, sent_n, sent);", "	crumb_submit(ctx->device, ctx->queue, sent_n, sent);")
    s = swap(s, "	wgpuQueueSubmit(ctx->queue, 1, &cmd);\n	wgpuCommandBufferRelease(cmd);\n	wgpuCommandEncoderRelease(enc);\n	if (u != NULL)", '	crumb_one(ctx->queue, &cmd, "copying the corners into a bigger store");\n	wgpuCommandBufferRelease(cmd);\n	wgpuCommandEncoderRelease(enc);\n	if (u != NULL)')
    s = swap(s, "	wgpuQueueSubmit(ctx->queue, 1, &cb);", '	crumb_one(ctx->queue, &cb, "copying a picture into the picture store");')
    s = swap(s, "	if (!on || (bbr_spread_up < max_up", "	if (!on || (!crumb_cut() && bbr_spread_up < max_up")
    # BBR_NOSTENCIL=1: every draw stays, but no mask is written or checked, so the chip's mask unit is never used
    s, n = re.subn(r"compare = WGPUCompareFunction_Equal;", "compare = crumb_masks() ? WGPUCompareFunction_Equal : WGPUCompareFunction_Always;", s); assert n > 8, n
    s, n = re.subn(r"stencilWriteMask = 0xFF;", "stencilWriteMask = crumb_masks() ? 0xFF : 0;", s); assert n == 3, n
    s = swap(s, "extern int crumb_on, crumb_cut(void)", "extern int crumb_masks(void), crumb_on, crumb_cut(void)")
    return s + "\nvoid bbr_crumb_edge(WebGPURenderContext* ctx) { if (crumb_on > 0 && ctx->renderer_ok && crumb_cut()) bbr_spread(ctx); }\n"
def display(s):
    old = """static void avm2_render_node_in(Avm2Context* ctx, Avm2Object* obj,
                             const Mat* parent_world, double parent_alpha,
                             const Avm2Cx* parent_cx)
{
"""
    i = s.rindex(old)
    assert s.count(old) == 1, s.count(old)
    head = old.replace("avm2_render_node_in", "crumb_node_in")
    s = s[:i] + "extern int crumb_enter(const char*, unsigned); extern void crumb_leave(void);\nextern void bbr_crumb_edge(WebGPURenderContext*); extern int crumb_force;\n" + head[:-2].rstrip() + ";\n" + old + """	const int out = crumb_enter(obj->cls != NULL ? obj->cls->name.name : NULL, obj->cls != NULL ? obj->cls->name.name_len : 0);
	if (crumb_force) bbr_crumb_edge(context);
	if (!out) crumb_node_in(ctx, obj, parent_world, parent_alpha, parent_cx);
	crumb_leave();
	if (crumb_force) bbr_crumb_edge(context);
}
""" + head + s[i + len(old):]
    # BBR_NOLETTERS=1: no letter of any text is drawn; everything else stays
    s, n = re.subn(r"(\nstatic void avm2_render_glyphs\([^;{]*\)\n\{\n)", r"\1	{ extern int crumb_noletters(void); if (crumb_noletters()) return; }\n", s); assert n == 1, n
    n = 0
    for f in ("bitmap", "shape", "morph", "graphics", "text", "statictext", "textline"):
        s, k = re.subn(rf"(\nstatic void avm2_render_{f}\([^;{{]*\)\n\{{\n)", r"\1	{ extern int crumb_left_out(void); if (crumb_left_out()) return; }\n", s); n += k
    assert n == 7, n
    return s
if __name__ == "__main__":
    guard.heavy("building the freeze finder", 1.2)
    SRC.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    for f, how in (("render_webgpu.c", renderer), ("avm2_display.c", display)):
        (SRC/f).write_text(how((WIN/"patched"/f).read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    shutil.copy2(ROOT/"tools/crumb.c", SRC/"crumb.c")
    head = (ROOT/"tools/build_win.py").read_text(encoding="utf-8"); head = head[:head.index("def compile_one")]
    b = {"__file__": str(ROOT/"tools/build_win.py"), "__name__": "part"}; argv, sys.argv = sys.argv, ["build_win.py", "all"]; exec(head, b); sys.argv = argv
    def run(cmd, **kw):
        r = subprocess.run([str(c) for c in cmd], env=b["ENV"], capture_output=True, text=True, errors="replace", **kw)
        if r.returncode: sys.exit("FAILED\n" + "\n".join(l for l in r.stderr.splitlines() if "error" in l)[:3000])
    jobs = [subprocess.Popen([str(c) for c in [b["CC"], *b["FLAGS"], *(f"-I{i}" for i in b["INC"]), "-O2", "-c", SRC/f, "-o", SRC/(f[:-2] + ".o")]], env=b["ENV"], cwd=b["TAB"], stderr=subprocess.PIPE, text=True, errors="replace") for f in ("render_webgpu.c", "avm2_display.c", "crumb.c")]
    said = [p.communicate()[1] for p in jobs]
    if any(p.returncode for p in jobs): sys.exit("FAILED\n" + "\n".join(l for e in said for l in e.splitlines() if "error" in l)[:3000])
    objs = (WIN/"objs.rsp").read_text()
    for f in ("render_webgpu", "avm2_display"): objs = swap(objs, (b["OBJ"]/f"{f}.o").as_posix(), (SRC/f"{f}.o").as_posix())
    rsp = SRC/"objs.rsp"; rsp.write_text(objs + f'\n"{(SRC/"crumb.o").as_posix()}"')
    run([b["CC"], f"@{rsp}", "-o", OUT/"BurritoBisonRevenge.exe", "-Wl,--stack,75497472", "-Wl,-S", f"-L{b['SDL']/'lib'}", "-lSDL3", b["WG"]/"lib/libwgpu_native.dll.a", "-lm", "-l:libwinpthread.a"])
    subprocess.run(["compact.exe", "/C", "/I", "/Q", str(OUT/"BurritoBisonRevenge.exe")], capture_output=True)
    for dll in ("SDL3.dll", "wgpu_native.dll"): shutil.copy2(WIN/"app"/dll, OUT)
    shutil.copy2(WIN/"lunch/app/settings.ini", OUT)
    import game_data; game_data.share(WIN/"app", OUT)
    print("PASS built", OUT/"BurritoBisonRevenge.exe", (OUT/"BurritoBisonRevenge.exe").stat().st_size >> 20, "MB")
