// Makes the recompiler about a third faster. It was compiled so that every call which might throw goes out to
// JavaScript (invoke_*) and back in, only to put a try around it. Here the same try is made in WebAssembly itself, as a
// small second module, so those calls never leave it. If this Node cannot do that, the original way is used.
"use strict";

const I32 = 0x7f, VOID = 0x40, F32 = 0x7d, F64 = 0x7c, I64 = 0x7e;
const uint = n => { const out = []; do { let b = n & 127; n >>>= 7; out.push(n ? b | 128 : b); } while (n); return out; };
const text = s => [...uint(s.length), ...Buffer.from(s)];
const list = items => [...uint(items.length), ...items.flat()];
const section = (id, body) => [id, ...uint(body.length), ...body];

// The parameter and result types of each imported function: name: [[...], [...]]
function imports(b) {
  let p = 8;
  const num = () => { let n = 0, s = 0, c; do { c = b[p++]; n |= (c & 127) << s; s += 7; } while (c & 128); return n >>> 0; };
  const name = () => { const n = num(); p += n; return b.latin1Slice(p - n, p); };
  const types = [], found = {};
  while (p < b.length) {
    const id = b[p++], size = num(), end = p + size;
    if (id === 1)
      for (let n = num(); n > 0; n--) {
        if (b[p++] !== 0x60) throw Error("Unexpected type");
        const some = () => Array.from({ length: num() }, () => b[p++]);
        types.push([some(), some()]);
      }
    if (id === 2)
      for (let n = num(); n > 0; n--) {
        name();
        const what = name();
        if (b[p++] !== 0) throw Error("Unexpected import");
        found[what] = types[num()];
      }
    p = end;
  }
  return found;
}

const GET = 0, RESTORE = 1, THREW = 2, FIRST = 3;   // the first places in the small module's table

function build(all, names, size) {
  const types = [], type = (args, back) => {
    const t = [0x60, ...uint(args.length), ...args, ...uint(back.length), ...back], key = t.join();
    let i = types.findIndex(x => x.join() === key);
    if (i < 0) i = types.push(t) - 1;
    return i;
  };
  const get = type([], [I32]), restore = type([I32], []), threw = type([I32, I32], []);
  const call = t => [0x11, ...uint(t), 0];
  const zero = { [I32]: [0x41, 0], [I64]: [0x42, 0], [F32]: [0x43, 0, 0, 0, 0], [F64]: [0x44, 0, 0, 0, 0, 0, 0, 0, 0] };
  const own = [], code = [];
  for (const name of names) {
    const [args, back] = all[name], sp = args.length;
    own.push(uint(type(args, back)));
    const body = [
      1, 1, I32,                                                // one local: the stack's place before the call
      0x41, GET, ...call(get), 0x21, ...uint(sp),
      0x06, back.length ? back[0] : VOID,                       // try
      ...args.slice(1).flatMap((_, i) => [0x20, ...uint(i + 1)]),
      0x20, 0, 0x41, FIRST, 0x6a, ...call(type(args.slice(1), back)),
      0x19,                                                     // catch_all: as invoke_* does it
      0x20, ...uint(sp), 0x41, RESTORE, ...call(restore),
      0x41, 1, 0x41, 0, 0x41, THREW, ...call(threw),
      ...(back.length ? zero[back[0]] : []),
      0x0b, 0x0b];
    code.push([...uint(body.length), ...body]);
  }
  return Buffer.from([0, 0x61, 0x73, 0x6d, 1, 0, 0, 0,
    ...section(1, list(types)), ...section(3, list(own)), ...section(4, [1, 0x70, 0, ...uint(size + FIRST)]),
    ...section(7, list([[...text("table"), 1, 0], ...names.map((n, i) => [...text(n), 0, ...uint(i)])])),
    ...section(10, list(code))]);
}

// For the recompiler's own start option of the same name. `state.aborted` is set when it gave up: a try here also
// holds that, so the caller has to look.
module.exports = (wasm, state) => (info, done) => {
  const main = new WebAssembly.Module(wasm);
  const all = imports(wasm), names = Object.keys(all).filter(n => n.startsWith("invoke_"));
  const env = { ...info.env }, giveUp = env._abort_js;
  env._abort_js = () => { state.aborted = true; giveUp(); };
  let small = null;
  try {
    small = new WebAssembly.Instance(new WebAssembly.Module(build(all, names, 65536))).exports;
    for (const n of names) env[n] = small[n];
  } catch (e) { small = null; }
  const inst = new WebAssembly.Instance(main, { ...info, env });
  if (small) {
    const x = inst.exports, from = x.__indirect_function_table;
    if (from.length > 65536) throw Error("Unexpected table size");
    small.table.set(GET, x.emscripten_stack_get_current);
    small.table.set(RESTORE, x._emscripten_stack_restore);
    small.table.set(THREW, x.setThrew);
    for (let i = 0; i < from.length; i++) { const f = from.get(i); if (f) small.table.set(i + FIRST, f); }
  }
  done(inst, main);
};
