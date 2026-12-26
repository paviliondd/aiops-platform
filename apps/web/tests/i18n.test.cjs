const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const { load } = require("./load.cjs");

const root = path.join(__dirname, "..");
const { vi } = load("vi.ts"), { en } = load("en.ts");
const inLanguage = (lang) => load("i18n.ts", { document: { documentElement: { lang } } });

function sources(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => entry.isDirectory() ? sources(path.join(dir, entry.name))
    : /\.tsx?$/.test(entry.name) ? [path.join(dir, entry.name)] : []);
}

function literalKeys() {
  const keys = new Map();
  for (const file of [...sources(path.join(root, "app")), ...sources(path.join(root, "lib"))]) {
    const tree = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
    const visit = (node) => {
      if (ts.isCallExpression(node) && node.expression.getText() === "t" && node.arguments[0] && ts.isStringLiteralLike(node.arguments[0])) {
        keys.set(node.arguments[0].text, path.relative(root, file));
      }
      ts.forEachChild(node, visit);
    };
    visit(tree);
  }
  return keys;
}

test("every interface sentence has a Vietnamese translation", () => {
  const missing = [...literalKeys()].filter(([key]) => !(key in vi)).map(([key, file]) => `${file}: ${key}`);
  assert.deepEqual(missing, []);
});

test("labels rendered from lists are translated", () => {
  const nav = fs.readFileSync(path.join(root, "app/Nav.tsx"), "utf8");
  const labels = [...nav.matchAll(/label: "([^"]+)"/g)].map(m => m[1]);
  assert.ok(labels.length > 15);
  assert.deepEqual(labels.filter(label => !(label in vi)), []);
});

test("both languages define the same codes and placeholders", () => {
  assert.deepEqual(Object.keys(en).filter(key => !(key in vi)), []);
  for (const [key, text] of Object.entries(vi)) {
    const names = (value) => [...value.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort();
    assert.deepEqual(names(text), names(en[key] ?? (/^[a-z-]+:/.test(key) ? text : key)), key);
  }
});

test("language, placeholders and unknown codes", () => {
  const english = inLanguage("en"), vietnamese = inLanguage("vi");
  assert.equal(english.t("{n} times", { n: 3 }), "3 times");
  assert.equal(vietnamese.t("{n} times", { n: 3 }), "3 lần");
  assert.equal(english.t("fact:exit_codes"), "exit codes");
  assert.equal(vietnamese.t("no such sentence"), "no such sentence");
  assert.equal(english.codeText("totally_new_code"), null);
  assert.equal(vietnamese.codeText("invalid_credentials"), vi["error:invalid_credentials"]);
  assert.equal(vietnamese.pick({ vi: "a", en: "b" }), "a");
  assert.equal(inLanguage("fr").getLang(), "vi");
});
