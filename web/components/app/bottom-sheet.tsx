"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Close after a downward drag of a quarter of the sheet (at least 80 px) or a quick flick. */
export function shouldDismiss(dy: number, ms: number, sheetHeight: number): boolean {
  if (dy <= 0) return false;
  const velocity = dy / Math.max(ms, 1); // px per ms
  return dy > Math.max(80, sheetHeight / 4) || (velocity > 0.6 && dy > 24);
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A bottom sheet with a drag handle. `modal`: dims what's behind, traps focus, closes on
 * Escape, on the backdrop or by swiping down. Not modal ("persistent"): sits over a map and
 * can't be dismissed; swiping only collapses it to its peek height.
 */
export function BottomSheet({
  open = true,
  modal = false,
  title,
  onClose,
  children,
  className,
  labelledBy,
}: {
  open?: boolean;
  modal?: boolean;
  title?: string; // accessible name when there's no visible heading id
  onClose?: () => void;
  children: ReactNode;
  className?: string;
  labelledBy?: string;
}) {
  const sheet = useRef<HTMLDivElement>(null);
  const drag = useRef<{ y: number; t: number } | null>(null);
  const [dy, setDy] = useState(0);
  const [collapsed, setCollapsed] = useState(false);
  const fallbackId = useId();

  // Modal: focus inside, keep it there, Escape closes, focus returns where it was.
  useEffect(() => {
    if (!open || !modal) return;
    const previous = document.activeElement as HTMLElement | null;
    const main = document.getElementById("app-main");
    main?.setAttribute("inert", "");
    const first = sheet.current?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? sheet.current)?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose?.();
        return;
      }
      if (event.key !== "Tab" || !sheet.current) return;
      const items = [...sheet.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
      if (!items.length) return;
      const [head, tail] = [items[0], items[items.length - 1]];
      if (event.shiftKey && document.activeElement === head) {
        event.preventDefault();
        tail.focus();
      } else if (!event.shiftKey && document.activeElement === tail) {
        event.preventDefault();
        head.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      main?.removeAttribute("inert");
      previous?.focus?.();
    };
  }, [open, modal, onClose]);

  if (!open) return null;

  const onPointerDown = (event: React.PointerEvent) => {
    drag.current = { y: event.clientY, t: performance.now() };
    (event.target as HTMLElement).setPointerCapture?.(event.pointerId);
  };
  const onPointerMove = (event: React.PointerEvent) => {
    if (drag.current) setDy(Math.max(0, event.clientY - drag.current.y));
  };
  const onPointerUp = (event: React.PointerEvent) => {
    if (!drag.current) return;
    const moved = event.clientY - drag.current.y;
    const ms = performance.now() - drag.current.t;
    drag.current = null;
    setDy(0);
    if (moved < -24) setCollapsed(false);
    else if (shouldDismiss(moved, ms, sheet.current?.offsetHeight ?? 400)) {
      if (modal) onClose?.();
      else setCollapsed(true);
    }
  };

  const body = (
    <div
      ref={sheet}
      role="dialog"
      aria-modal={modal || undefined}
      aria-label={labelledBy ? undefined : (title ?? "Details")}
      aria-labelledby={labelledBy}
      tabIndex={-1}
      className={cn(
        "safe-bottom relative z-30 flex max-h-[88dvh] flex-col rounded-t-[28px] bg-card px-4 pt-2.5 pb-4 shadow-[0_-8px_30px_rgba(23,32,27,0.14)] outline-none motion-safe:transition-transform",
        className,
      )}
      style={{ transform: dy ? `translateY(${dy}px)` : undefined }}
    >
      <div
        className="-mx-4 -mt-2.5 flex h-7 cursor-grab touch-none items-center justify-center"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => {
          drag.current = null;
          setDy(0);
        }}
      >
        <span aria-hidden="true" className="h-[5px] w-10 rounded-full bg-line-strong" />
        {!modal ? (
          <button
            type="button"
            className="sr-only focus:not-sr-only focus:absolute focus:top-1 focus:right-4 focus:rounded focus:bg-card focus:px-2 focus:text-xs"
            onClick={() => setCollapsed((c) => !c)}
            aria-expanded={!collapsed}
            aria-controls={fallbackId}
          >
            {collapsed ? "Show details" : "Hide details"}
          </button>
        ) : null}
      </div>
      <div id={fallbackId} className={cn("flex min-h-0 flex-col gap-3.5 overflow-y-auto", collapsed && "max-h-24 overflow-hidden")}>
        {children}
      </div>
    </div>
  );

  if (!modal) return body;
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center">
      <button
        type="button"
        aria-label="Close"
        tabIndex={-1}
        className="absolute inset-0 bg-[rgba(23,32,27,0.45)]"
        onClick={() => onClose?.()}
      />
      <div className="relative w-full min-[481px]:max-w-[430px]">{body}</div>
    </div>
  );
}
