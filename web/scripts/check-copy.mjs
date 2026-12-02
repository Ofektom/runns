// Fails if user-facing web source uses the internal word "escrow" (CLAUDE.md rule 14).
// Public copy says: "Your money is held safe until you confirm delivery."
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOTS = ["app", "components", "public", "lib"];
const EXTENSIONS = /\.(tsx?|jsx?|mdx?|json|html|webmanifest|svg|css)$/;
const FORBIDDEN = /escrow/i;

function* walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* walk(path);
    else if (EXTENSIONS.test(name)) yield path;
  }
}

const hits = [];
for (const root of ROOTS) {
  for (const file of walk(root)) {
    readFileSync(file, "utf8")
      .split("\n")
      .forEach((line, i) => {
        if (FORBIDDEN.test(line)) hits.push(`${file}:${i + 1}: ${line.trim()}`);
      });
  }
}

if (hits.length) {
  console.error('User-facing copy must not say "escrow". Say "Your money is held safe until you confirm delivery."');
  console.error(hits.join("\n"));
  process.exit(1);
}
console.log("check:copy ok");
