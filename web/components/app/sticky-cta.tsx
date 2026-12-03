import { cn } from "@/lib/utils";
import type { ReactNode } from "react";

/** The bar at the bottom of a step: an optional summary, then the main action. */
export function StickyCta({ children, summary, className }: { children: ReactNode; summary?: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "safe-bottom sticky bottom-0 z-20 mt-auto rounded-t-[28px] bg-card px-4 pt-3 pb-4 shadow-[0_-8px_30px_rgba(23,32,27,0.10)]",
        className,
      )}
    >
      {summary ? <div className="mb-3">{summary}</div> : null}
      {children}
    </div>
  );
}

export const ctaClass =
  "flex min-h-14 w-full items-center justify-center gap-2 rounded-2xl bg-primary px-4 text-base font-semibold text-white shadow-[0_6px_16px_rgba(7,94,84,0.28)] transition-colors hover:bg-primary-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-muted disabled:shadow-none";

export const ghostClass =
  "flex min-h-12 items-center justify-center gap-2 rounded-[14px] border border-line-strong bg-card px-4 text-[15px] font-semibold text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50";

export const chipClass =
  "inline-flex min-h-11 items-center gap-1.5 whitespace-nowrap rounded-full border border-[#e2e0d8] bg-card px-3.5 text-sm font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-white aria-checked:border-primary aria-checked:bg-primary aria-checked:text-white";
