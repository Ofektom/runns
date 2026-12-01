import type { CSSProperties } from "react";

import { cn } from "@/lib/utils";

import { ACCENT_INDEX, LETTERS, TONES, letterVars, type BrandTone } from "./letters";

type RunnsLoaderProps = {
  /** Font size in px: 72 for full page and splash, 28 inline in panels. */
  size?: number;
  tone?: BrandTone;
  className?: string;
};

/**
 * The animated wordmark (docs/wireframes/BRAND.md, keyframes from html/brand.html). CSS only:
 * it appears after 300 ms so fast loads never flash it, and under reduced motion only fades.
 */
export function RunnsLoader({ size = 72, tone = "light", className }: RunnsLoaderProps) {
  const colours = TONES[tone];
  return (
    <span
      role="status"
      aria-label="Loading"
      data-tone={tone}
      className={cn("runns-loader", className)}
      style={{ fontSize: size, color: colours.base }}
    >
      {LETTERS.map(({ letter, r, y }, i) => (
        <span
          key={i}
          aria-hidden="true"
          className={cn("runns-loader-letter", i === ACCENT_INDEX && "runns-loader-accent")}
          style={
            {
              ...letterVars(r, y),
              animationDelay: `${i * 0.1}s`,
              ...(i === ACCENT_INDEX ? { color: colours.accent } : {}),
            } as CSSProperties
          }
        >
          {letter}
        </span>
      ))}
    </span>
  );
}

/** A full-screen centred loader: light on ground, or dark on primary green (the PWA splash). */
export function FullPageLoader({ tone = "light" }: { tone?: BrandTone }) {
  return (
    <div
      className={cn(
        "flex min-h-screen flex-1 items-center justify-center",
        tone === "dark" ? "bg-primary" : "bg-ground",
      )}
    >
      <RunnsLoader size={72} tone={tone} />
    </div>
  );
}
