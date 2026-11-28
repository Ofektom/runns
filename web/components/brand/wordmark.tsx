import { cn } from "@/lib/utils";

// Per-letter tilt and baseline nudge from docs/wireframes/BRAND.md.
const LETTERS: ReadonlyArray<readonly [string, string]> = [
  ["r", "rotate(-8deg) translateY(1px)"],
  ["u", "rotate(6deg) translateY(-2px)"],
  ["n", "rotate(-4deg) translateY(2px)"],
  ["n", "rotate(7deg) translateY(-1px)"],
  ["s", "rotate(-6deg) translateY(1px)"],
];

type WordmarkProps = {
  /** Font size in px: 24 (admin sidebar), 30 (landing header), 22 (tracking header). */
  size?: number;
  /** Any CSS colour. Defaults to ink. */
  color?: string;
  className?: string;
};

/** The "runns" wordmark. Used for the brand name only, never for other text. */
export function Wordmark({ size = 24, color = "var(--ink)", className }: WordmarkProps) {
  return (
    <span
      role="img"
      aria-label="Runns"
      className={cn("inline-flex select-none items-baseline", className)}
      style={{
        fontFamily: "var(--font-wordmark)",
        fontWeight: 700,
        fontSize: size,
        lineHeight: 1,
        letterSpacing: "0.03em",
        color,
      }}
    >
      {LETTERS.map(([letter, transform], i) => (
        <span key={i} aria-hidden="true" style={{ display: "inline-block", transform }}>
          {letter}
        </span>
      ))}
    </span>
  );
}

type LogoTileProps = {
  /** Tile edge in px. */
  size?: number;
  background?: string;
  color?: string;
  className?: string;
};

/** Rounded square holding a single lowercase "r" in Gluten 700, rotated -8deg. */
export function LogoTile({ size = 36, background = "var(--primary)", color = "#ffffff", className }: LogoTileProps) {
  return (
    <span
      aria-hidden="true"
      className={cn("inline-flex shrink-0 items-center justify-center", className)}
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.28), background }}
    >
      <span
        style={{
          fontFamily: "var(--font-wordmark)",
          fontWeight: 700,
          fontSize: Math.round(size * 0.62),
          lineHeight: 1,
          color,
          display: "inline-block",
          transform: "rotate(-8deg) translateY(1px)",
        }}
      >
        r
      </span>
    </span>
  );
}
