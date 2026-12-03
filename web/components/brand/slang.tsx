import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A Nigerian slang word in Runns copy ("runs": getting things done), set apart so it isn't
 * read as the English verb: italic, a little larger (italics read smaller), and a shade of
 * the brand colours that keeps AA contrast on its background. No quotation marks.
 */
export function Slang({
  children,
  tone = "light",
}: {
  children: ReactNode;
  tone?: "light" | "dark" | "light-then-dark"; // light-then-dark: light ground on phones, green from md up
}) {
  return (
    <em
      className={cn(
        "text-[1.1em] leading-none font-bold italic",
        tone === "dark" ? "text-amber-light" : tone === "light-then-dark" ? "text-primary md:text-amber-light" : "text-primary",
      )}
    >
      {children}
    </em>
  );
}
