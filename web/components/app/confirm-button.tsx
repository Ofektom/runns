"use client";

import { useEffect, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/** A button for something that can't be undone: the first tap asks, the second does it.
 * The question goes away after a few seconds. */
export function ConfirmButton({
  children,
  confirm,
  onConfirm,
  className,
  disabled,
}: {
  children: ReactNode;
  confirm: ReactNode;
  onConfirm: () => void;
  className?: string;
  disabled?: boolean;
}) {
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    if (!asking) return;
    const timer = setTimeout(() => setAsking(false), 4_000);
    return () => clearTimeout(timer);
  }, [asking]);
  return (
    <button
      type="button"
      disabled={disabled}
      aria-live="polite"
      className={cn(
        "min-h-11 rounded-full px-3 text-[13px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
        asking ? "bg-critical-bg text-critical" : "text-muted",
        className,
      )}
      onClick={() => {
        if (asking) {
          setAsking(false);
          onConfirm();
        } else setAsking(true);
      }}
    >
      {asking ? confirm : children}
    </button>
  );
}
