import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { WhatsAppButton } from "@/components/brand/whatsapp-button";
import { whatsappChatUrl } from "@/lib/whatsapp";

const URL = "https://wa.me/2348000000000";

function logo(html: string): string {
  const match = /<img data-testid="whatsapp-logo"[^>]*>/.exec(html);
  expect(match).not.toBeNull();
  return match![0];
}

describe("WhatsAppButton", () => {
  it("renders the same logo element in both modes", () => {
    const human = renderToStaticMarkup(<WhatsAppButton url={URL} mode="human" />);
    const assistant = renderToStaticMarkup(<WhatsAppButton url={URL} mode="assistant" />);
    expect(logo(human)).toBe(logo(assistant));
  });

  it("draws the ring only in assistant mode, outside the link", () => {
    const human = renderToStaticMarkup(<WhatsAppButton url={URL} mode="human" />);
    const assistant = renderToStaticMarkup(<WhatsAppButton url={URL} mode="assistant" />);
    expect(human).not.toContain("whatsapp-ring");
    expect(assistant).toContain('data-testid="whatsapp-ring"');
    // The ring is a sibling of the link, never inside the logo's box.
    expect(assistant.indexOf("whatsapp-ring")).toBeLessThan(assistant.indexOf("<a "));
    expect(assistant.slice(assistant.indexOf("<a "))).not.toContain("whatsapp-ring");
  });

  it("has no text: its name is WhatsApp", () => {
    const html = renderToStaticMarkup(<WhatsAppButton url={URL} mode="assistant" />);
    expect(html).toContain('aria-label="WhatsApp"');
    expect(html.replace(/<[^>]+>/g, "")).toBe("");
  });

  it("is hidden without a valid one-to-one link", () => {
    expect(renderToStaticMarkup(<WhatsAppButton url={null} />)).toBe("");
    expect(renderToStaticMarkup(<WhatsAppButton url="https://chat.whatsapp.com/AbCdEf" />)).toBe("");
  });

  it.each([
    ["https://wa.me/2348000000000", "https://wa.me/2348000000000"],
    ["https://wa.me/2348000000000?text=Hi", "https://wa.me/2348000000000?text=Hi"],
    ["http://wa.me/2348000000000", null],
    ["https://chat.whatsapp.com/AbCdEf", null],
    ["https://wa.me/+2348000000000", null],
    ["https://evil.example/wa.me/2348000000000", null],
    ["https://wa.me/", null],
  ])("accepts only one-to-one wa.me links: %s", (raw, expected) => {
    expect(whatsappChatUrl(raw)).toBe(expected);
  });

  it("keeps a still ring under reduced motion", () => {
    const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");
    const reduced = css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reduced).toMatch(/\.wa-ring\s*\{[^}]*animation:\s*none/);
  });
});

describe("the Runns WhatsApp number", () => {
  // Only env examples and docs may hold it; code reads NEXT_PUBLIC_WHATSAPP_CHAT_URL.
  const NUMBER = /(?:\+?234|0)\s*907\s*909\s*5259/;
  const ROOT = join(__dirname, "..", "..");
  const SKIP = new Set(["node_modules", ".next", ".git", "test-results", "playwright-report", ".venv", "__pycache__", "docs", "deploy", "prompts"]);

  function* walk(dir: string): Generator<string> {
    for (const name of readdirSync(dir)) {
      if (SKIP.has(name)) continue;
      const path = join(dir, name);
      if (statSync(path).isDirectory()) yield* walk(path);
      else if (/\.(tsx?|jsx?|mjs|py|json|css|html|ya?ml|toml)$/.test(name)) yield path;
    }
  }

  it("appears nowhere in web/ or backend/app/", () => {
    const hits: string[] = [];
    for (const base of [join(ROOT, "web"), join(ROOT, "backend", "app")]) {
      for (const file of walk(base)) {
        if (file.includes(".env.example") || file.endsWith("whatsapp-button.test.tsx")) continue;
        if (NUMBER.test(readFileSync(file, "utf8"))) hits.push(relative(ROOT, file));
      }
    }
    expect(hits).toEqual([]);
  });
});
