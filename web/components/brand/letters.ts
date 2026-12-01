// The wordmark's letters, per docs/wireframes/BRAND.md. scripts/brand/build_icons.py uses the same
// table for the icons. The 4th letter (the second "n") is the accent.
export const LETTERS = [
  { letter: "r", r: "-8deg", y: "1px" },
  { letter: "u", r: "6deg", y: "-2px" },
  { letter: "n", r: "-4deg", y: "2px" },
  { letter: "n", r: "7deg", y: "-1px" },
  { letter: "s", r: "-6deg", y: "1px" },
] as const;

export const ACCENT_INDEX = 3;

export type BrandTone = "light" | "dark";

/** Base and accent letter colours for each tone (tokens in app/globals.css). */
export const TONES: Record<BrandTone, { base: string; accent: string }> = {
  light: { base: "var(--ink)", accent: "var(--accent-on-light)" },
  dark: { base: "var(--cream)", accent: "var(--accent-on-dark)" },
};

/** Per-letter CSS variables read by the .runns-letter and loader rules in globals.css. */
export function letterVars(r: string, y: string): Record<"--r" | "--y", string> {
  return { "--r": r, "--y": y };
}
