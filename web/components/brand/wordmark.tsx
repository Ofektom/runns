import type { CSSProperties } from "react";

import { cn } from "@/lib/utils";

import { ACCENT_INDEX, LETTERS, TONES, letterVars, type BrandTone } from "./letters";

type WordmarkProps = {
  /** Font size in px: 24 (admin sidebar, agent header), 30 (sign-in, landing header), 22 (tracking header). */
  size?: number;
  /** "light" on ground or white (ink letters), "dark" on primary green (cream letters). */
  tone?: BrandTone;
  className?: string;
};

/** The "runns" wordmark, which is also the logo. Used for the brand name only, never for other text. */
export function Wordmark({ size = 24, tone = "light", className }: WordmarkProps) {
  const colours = TONES[tone];
  return (
    <span
      role="img"
      aria-label="Runns"
      data-tone={tone}
      className={cn("runns-wordmark", className)}
      style={{ fontSize: size, color: colours.base }}
    >
      {LETTERS.map(({ letter, r, y }, i) => (
        <span
          key={i}
          aria-hidden="true"
          className="runns-letter"
          style={{ ...letterVars(r, y), ...(i === ACCENT_INDEX ? { color: colours.accent } : {}) } as CSSProperties}
        >
          {letter}
        </span>
      ))}
    </span>
  );
}
