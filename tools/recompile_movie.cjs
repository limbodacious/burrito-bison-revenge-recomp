// Recompile the verified main game (no extra arguments) or one of its two children.
"use strict";
const fs = require("node:fs"), path = require("node:path");
const [swf, out, prefix, base] = process.argv.slice(2);

(async () => {
  const main = prefix === undefined;
  if (!main && !((prefix === "snd_" && base === "2000") || (prefix === "jb_" && base === "4000")))
    throw Error("Unexpected child movie");
  const lib = path.resolve(__dirname, "../recompiler/SWFRecomp.js");
  const wasm = lib.replace(/\.js$/, ".wasm");
  const log = [];
  const mk = require(lib);
  const M = await mk({ wasmBinary: fs.readFileSync(wasm), print: t => log.push(t), printErr: t => log.push(t) });
  const config = '[input]\npath_to_swf = "input.swf"\noutput_tags_folder = "RecompiledTags"\n' +
    'output_scripts_folder = "RecompiledScripts"\ntry_helper = true\ntu_split = 1500000\n' +
    (main ? 'skip_avm1_payload = true\n' : `child_movie = true\nsymbol_prefix = "${prefix}"\nchar_id_base = ${base}\n`);
  M.FS.writeFile("input.swf", fs.readFileSync(swf));
  M.FS.writeFile("config.toml", config);
  const rc = M.callMain(["config.toml"]);
  const dirs = ["RecompiledTags", "RecompiledScripts", "RecompiledABC"];
  const counts = [5, 3, main ? 872 : prefix === "snd_" ? 5 : 7];
  if (rc !== 0) throw Error(`Recompiler returned ${rc}\n${log.slice(-6).join("\n")}`);
  for (const [i, dir] of dirs.entries()) {
    const names = M.FS.readdir(dir).filter(f => f !== "." && f !== "..");
    if (names.length !== counts[i]) throw Error(`Unexpected output count in ${dir}: ${names.length}`);
    fs.mkdirSync(path.join(out, dir), { recursive: true });
    for (const f of names) {
      if (!/^[A-Za-z0-9_]+\.[ch]$/.test(f)) throw Error("Unexpected recompiler filename");
      fs.writeFileSync(path.join(out, dir, f), M.FS.readFile(dir + "/" + f), { flag: "wx" });
    }
  }
  fs.writeFileSync(path.join(out, "config.toml"), config, { flag: "wx" });
  fs.writeFileSync(path.join(out, "recompiler.log"), log.join("\n"), { flag: "wx" });
})().catch(e => { console.error(e); process.exitCode = 1; });
