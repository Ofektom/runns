import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { Wordmark } from "@/components/brand/wordmark";

/** The colour of each aria-hidden letter, in order. */
function letterColours(html: string): (string | null)[] {
  const letters = [...html.matchAll(/<span aria-hidden="true"[^>]*style="([^"]*)"[^>]*>[a-z]<\/span>/g)];
  return letters.map(([, style]) => /(?:^|;)color:([^;]+)/.exec(style)?.[1] ?? null);
}

describe.each([
  ["Wordmark", Wordmark, 'role="img"', 'aria-label="Runns"'],
  ["RunnsLoader", RunnsLoader, 'role="status"', 'aria-label="Loading"'],
] as const)("%s", (_name, Component, role, label) => {
  it.each([
    ["light", "var(--ink)", "var(--accent-on-light)"],
    ["dark", "var(--cream)", "var(--accent-on-dark)"],
  ] as const)("tone=%s colours only the second n with the accent", (tone, base, accent) => {
    const html = renderToStaticMarkup(<Component tone={tone} />);
    expect(html).toContain(role);
    expect(html).toContain(label);
    expect(html).toContain(`color:${base}`);
    expect(letterColours(html)).toEqual([null, null, null, accent, null]);
  });

  it("defaults to the light tone", () => {
    expect(letterColours(renderToStaticMarkup(<Component />))[3]).toBe("var(--accent-on-light)");
  });

  it("spells runns with aria-hidden letters", () => {
    const html = renderToStaticMarkup(<Component />);
    const letters = [...html.matchAll(/<span aria-hidden="true"[^>]*>([a-z])<\/span>/g)].map((m) => m[1]);
    expect(letters.join("")).toBe("runns");
  });
});

describe("icons", () => {
  function* svgs(dir: string): Generator<string> {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) yield* svgs(path);
      else if (name.endsWith(".svg")) yield path;
    }
  }

  // Favicons and app icons can't load web fonts, so letters must be glyph paths.
  it("no SVG in public/ or app/ contains a <text> element", () => {
    const files = [...svgs("public"), ...svgs("app")];
    expect(files).toEqual(expect.arrayContaining(["app/icon.svg", "public/icons/icon.svg"]));
    const withText = files.filter((f) => /<text[\s>]/i.test(readFileSync(f, "utf8")));
    expect(withText).toEqual([]);
  });
});
