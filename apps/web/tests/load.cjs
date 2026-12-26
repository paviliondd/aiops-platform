// Loads a TypeScript module from lib/, including the modules it imports.
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

exports.load = function load(name, globals = {}, cache = {}) {
  const file = path.join(__dirname, "../lib", name);
  if (cache[file]) return cache[file];
  const { outputText } = ts.transpileModule(fs.readFileSync(file, "utf8"),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } });
  const exported = cache[file] = {};
  const local = (request) => load(`${request.replace(/^\.\//, "")}.ts`, globals, cache);
  new Function("exports", "require", ...Object.keys(globals), outputText)(exported, local, ...Object.values(globals));
  return exported;
};
