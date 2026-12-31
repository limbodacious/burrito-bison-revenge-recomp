// Recompile the verified main game or one of its two children.
// usage: node recompile_movie.cjs in.swf OUT_DIR --tables TABLES_DIR   (the game)
//        node recompile_movie.cjs in.swf OUT_DIR PREFIX ID_BASE        (a child)
// The game's draws.c is 356 MB of text, nearly all of it three tables. They go to TABLES_DIR as raw .bin files, with
// big_tables.S to include them and draws.c without them.
"use strict";
const fs = require("node:fs"), path = require("node:path");
const [swf, out, prefix, base] = process.argv.slice(2);

const BIG = ["shape_data", "path_data", "transform_data"];
const POW = Array.from({ length: 23 }, (_, i) => Number("1e" + i));

// The numbers of one table, from its "{" line to its "};" line. Returns where the text after it starts.
function numbers(b, at, isFloat, into) {
  let n = 0;
  for (;;) {
    let c = b[at];
    if (c === 125 && b[at + 1] === 59) break;   // };
    if (c === undefined) throw Error("Unterminated table");
    if (c <= 32 || c === 44 || c === 123 || c === 125) { at++; continue; }   // space , { }
    const from = at;
    let v = 0;
    if (!isFloat) {
      const hex = c === 48 && b[at + 1] === 120;   // 0x
      if (hex) at += 2;
      const digits = at;
      for (;; at++) {
        c = b[at];
        const d = c >= 48 && c <= 57 ? c - 48 : hex && c >= 65 && c <= 70 ? c - 55 : hex && c >= 97 && c <= 102 ? c - 87 : -1;
        if (d < 0) break;
        v = v * (hex ? 16 : 10) + d;
      }
      if (at === digits || v > 0xFFFFFFFF) throw Error("Bad number in a table");
      if (c === 117 || c === 85) c = b[++at];   // u
    } else {
      let digits = 0, after = -1, plain = true;
      const minus = c === 45;
      if (minus) c = b[++at];
      for (;; c = b[++at]) {
        if (c >= 48 && c <= 57) { v = v * 10 + c - 48; if (v > 0) digits++; if (after >= 0) after++; }
        else if (c === 46 && after < 0) after = 0;
        else if (c === 101 || c === 43 || c === 45) plain = false;   // 1e-05
        else break;
      }
      // Up to 15 digits and 22 places, one division gives exactly what a full number reader gives.
      if (!plain || digits > 15 || after > 22) v = Number(b.latin1Slice(from, at));
      else { if (after > 0) v /= POW[after]; if (minus) v = -v; }
      if (at === from || !Number.isFinite(v)) throw Error("Bad number in a table");
      if (c === 102 || c === 70) c = b[++at];   // f
    }
    if (!(c <= 32 || c === 44 || c === 125) || n >= into.length) throw Error("Unexpected text in a table");
    into[n++] = v;
  }
  if (n !== into.length) throw Error(`Wrong table size: ${n}, not ${into.length}`);
  return b.indexOf(10, at) + 1;
}

function splitTables(bytes, dir) {
  const b = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.length);
  fs.mkdirSync(dir, { recursive: true });
  const found = [];
  for (const name of BIG) {
    const at = b.indexOf(` ${name}[`);
    const from = b.lastIndexOf(10, at) + 1, end = b.indexOf("\n{\n", at);
    const m = at < 0 ? null : /^(u32|float) \w+\[(\d+)\]\[(\d+)\] =\s*$/.exec(b.latin1Slice(from, end));
    if (!m) throw Error(`Missing drawing table ${name}`);
    found.push({ name, from, data: end + 3, isFloat: m[1] === "float", count: m[2] * m[3] });
  }
  found.sort((x, y) => x.from - y.from);
  const rest = [], asm = [];
  let kept = 0;
  for (const t of found) {
    const values = new (t.isFloat ? Float32Array : Uint32Array)(t.count);
    rest.push(b.subarray(kept, t.from));
    kept = numbers(b, t.data, t.isFloat, values);
    fs.writeFileSync(path.join(dir, `${t.name}.bin`), Buffer.from(values.buffer), { flag: "wx" });
    asm.push(`\t.section .data.${t.name},"",@\n\t.globl ${t.name}\n\t.p2align 4\n\t.type ${t.name},@object\n` +
      `${t.name}:\n\t.incbin "${t.name}.bin"\n\t.size ${t.name}, ${t.count * 4}\n`);
  }
  rest.push(b.subarray(kept));
  fs.writeFileSync(path.join(dir, "draws.c"), Buffer.concat(rest), { flag: "wx" });
  fs.writeFileSync(path.join(dir, "big_tables.S"), asm.join("\n"), { flag: "wx" });
}

(async () => {
  const main = prefix === "--tables" && base !== undefined;
  if (!main && !((prefix === "snd_" && base === "2000") || (prefix === "jb_" && base === "4000")))
    throw Error("Unexpected child movie");
  const lib = path.resolve(__dirname, "../recompiler/SWFRecomp.js");
  const wasm = lib.replace(/\.js$/, ".wasm");
  const log = [];
  const mk = require(lib);
  const state = { aborted: false };
  const M = await mk({ instantiateWasm: require("./fast_calls.cjs")(fs.readFileSync(wasm), state), print: t => log.push(t), printErr: t => log.push(t) });
  const config = '[input]\npath_to_swf = "input.swf"\noutput_tags_folder = "RecompiledTags"\n' +
    'output_scripts_folder = "RecompiledScripts"\ntry_helper = true\ntu_split = 1500000\n' +
    (main ? 'skip_avm1_payload = true\n' : `child_movie = true\nsymbol_prefix = "${prefix}"\nchar_id_base = ${base}\n`);
  M.FS.writeFile("input.swf", fs.readFileSync(swf));
  M.FS.writeFile("config.toml", config);
  const rc = M.callMain(["config.toml"]);
  const dirs = ["RecompiledTags", "RecompiledScripts", "RecompiledABC"];
  const counts = [5, 3, main ? 872 : prefix === "snd_" ? 5 : 7];
  if (rc !== 0 || state.aborted) throw Error(`Recompiler returned ${rc}\n${log.slice(-6).join("\n")}`);
  for (const [i, dir] of dirs.entries()) {
    const names = M.FS.readdir(dir).filter(f => f !== "." && f !== "..");
    if (names.length !== counts[i]) throw Error(`Unexpected output count in ${dir}: ${names.length}`);
    fs.mkdirSync(path.join(out, dir), { recursive: true });
    for (const f of names) {
      if (!/^[A-Za-z0-9_]+\.[ch]$/.test(f)) throw Error("Unexpected recompiler filename");
      const data = M.FS.readFile(dir + "/" + f);
      if (main && f === "draws.c") splitTables(data, base);
      else fs.writeFileSync(path.join(out, dir, f), data, { flag: "wx" });
    }
  }
  fs.writeFileSync(path.join(out, "config.toml"), config, { flag: "wx" });
  fs.writeFileSync(path.join(out, "recompiler.log"), log.join("\n"), { flag: "wx" });
})().catch(e => { console.error(e); process.exitCode = 1; });
