// Prints every key name used by src/controller/keyboardLayout.ts as JSON: { tabs: {id: [names]}, all: [names] }
import ts from "typescript";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = readFileSync(join(root, "src", "controller", "keyboardLayout.ts"), "utf8");
const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 } }).outputText;
const mod = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

const tabs = {};
const all = new Set();
for (const tab of mod.KEY_TABS) {
  tabs[tab.id] = tab.rows.flat().map((k) => k.name);
  tabs[tab.id].forEach((n) => all.add(n));
}
console.log(JSON.stringify({ tabs, all: [...all] }));
