// User-facing words in the web app (website, customer app, agent PWA, admin).
//
// 1. CLAUDE.md rule 14: never the internal word "escrow". Public copy says "Your money is held
//    safe until you confirm delivery." (Any file, any line.)
// 2. BRAND.md "Wording: runs": "run"/"runs" (Nigerian slang) appear only in the allow-listed
//    headlines in copy-allowlist.json (shared with the backend copy test). Everywhere else say
//    order, shopping, delivery or trip. Only user-visible strings are checked, parsed with the
//    TypeScript compiler: string literals, template text and JSX text. Identifiers (runType,
//    run_type), comments and "Runns" are never flagged. A <Slang>runs</Slang> inside a heading
//    is checked against the heading's whole text.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import ts from "typescript";

const ROOT = join(fileURLToPath(import.meta.url), "..", "..");
const ROOTS = ["app", "components", "public", "lib"];
const EXTENSIONS = /\.(tsx?|jsx?|mdx?|json|html|webmanifest|svg|css)$/;
const TS_FILES = /\.(tsx?|jsx?)$/;
const ESCROW = /escrow/i;
export const RUNS = /\brun(s)?\b/i;
const SKIP = [/lib\/api\/schema\.d\.ts$/, /public\/vendor\//];

export function normalise(text) {
  return text
    .replace(/&nbsp;|&#160;|\u00a0/g, " ")
    .replace(/&apos;|&#39;/g, "'")
    .replace(/\s+/g, " ").trim().replace(/^[.!?,:;\s]+|[.!?,:;\s]+$/g, "").toLowerCase();
}

export function loadAllowlist(file = join(ROOT, "copy-allowlist.json")) {
  return new Set(JSON.parse(readFileSync(file, "utf8")).runs.map(normalise));
}

/** The visible text of a JSX element: its text children, nested elements and string expressions. */
function elementText(element) {
  let out = "";
  for (const child of element.children) {
    if (ts.isJsxText(child)) out += child.text;
    else if (ts.isJsxElement(child)) out += elementText(child);
    else if (ts.isJsxSelfClosingElement(child)) out += child.tagName.getText() === "br" ? " " : "";
    else if (ts.isJsxExpression(child) && child.expression && (ts.isStringLiteral(child.expression) || ts.isNoSubstitutionTemplateLiteral(child.expression))) {
      out += child.expression.text;
    }
  }
  return out;
}

function inAttributeOrImport(node) {
  for (let p = node.parent; p; p = p.parent) {
    if (ts.isImportDeclaration(p) || ts.isExportDeclaration(p)) return true;
    if (ts.isJsxAttribute(p)) {
      const name = p.name.getText();
      // className, href, testids and keys are code, not copy; aria-label, alt, title, placeholder are copy.
      return !["aria-label", "alt", "title", "placeholder", "label"].includes(name);
    }
    if (ts.isPropertyAssignment(p) && ["queryKey", "key", "href", "className"].includes(p.name.getText())) return true;
    if (ts.isCallExpression(p) && /\b(fetch|api\.(GET|POST|PATCH|DELETE)|unwrap|upload|setAttribute|querySelector|addEventListener|getItem|setItem)\b/.test(p.expression.getText())) return true;
  }
  return false;
}

/** "run"/"runs" in user-visible strings of one TS/TSX source, outside the allow-list. */
export function runsOffenders(source, fileName, allowlist) {
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, fileName.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const hits = [];
  const report = (node, text) => {
    const { line } = sf.getLineAndCharacterOfPosition(node.getStart());
    hits.push({ line: line + 1, text: text.trim().slice(0, 120) });
  };
  const visit = (node) => {
    if (ts.isJsxText(node) && RUNS.test(node.text)) {
      // A slang word inside a heading: judge the whole heading.
      let el = node.parent;
      while (el && !(ts.isJsxElement(el) && /^(h[1-6]|p|title|figcaption)$/.test(el.openingElement.tagName.getText()))) el = el.parent;
      const whole = el ? elementText(el) : node.text;
      if (!allowlist.has(normalise(whole))) report(node, whole);
    } else if ((ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) && RUNS.test(node.text) && !inAttributeOrImport(node)) {
      if (!allowlist.has(normalise(node.text))) report(node, node.text);
    } else if ((ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) && RUNS.test(node.text) && !inAttributeOrImport(node)) {
      report(node, node.text);
    }
    node.forEachChild(visit);
  };
  visit(sf);
  return hits;
}

function* walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* walk(path);
    else if (EXTENSIONS.test(name)) yield path;
  }
}

export function check() {
  const allowlist = loadAllowlist();
  const escrow = [];
  const runs = [];
  for (const root of ROOTS) {
    for (const file of walk(join(ROOT, root))) {
      const rel = file.slice(ROOT.length + 1);
      if (SKIP.some((re) => re.test(rel))) continue;
      const text = readFileSync(file, "utf8");
      text.split("\n").forEach((line, i) => {
        if (ESCROW.test(line)) escrow.push(`${rel}:${i + 1}: ${line.trim()}`);
      });
      if (TS_FILES.test(file)) for (const hit of runsOffenders(text, rel, allowlist)) runs.push(`${rel}:${hit.line}: ${hit.text}`);
    }
  }
  return { escrow, runs };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const { escrow, runs } = check();
  if (escrow.length) {
    console.error('User-facing copy must not say "escrow". Say "Your money is held safe until you confirm delivery."');
    console.error(escrow.join("\n"));
  }
  if (runs.length) {
    console.error('"run"/"runs" only in allow-listed headlines (copy-allowlist.json). Say order, shopping, delivery or trip.');
    console.error(runs.join("\n"));
  }
  if (escrow.length || runs.length) process.exit(1);
  console.log("check:copy ok");
}
