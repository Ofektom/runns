import type { ReactNode } from "react";

import type { Order, QuoteOption } from "@/lib/api/types";
import { formatKm, formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

export const HELD_SAFE =
  "Your money is held safe. The agent gets it in parts as they shop, each part backed by photos and prices you can see. Anything not spent comes back to you.";

export function StepHeader({ step, title, intro }: { step?: number; title: ReactNode; intro?: ReactNode }) {
  return (
    <div className="mb-5">
      {step ? <p className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Step {step} of 4</p> : null}
      <h1 className="text-2xl font-semibold text-ink">{title}</h1>
      {intro ? <p className="mt-1 text-sm text-muted">{intro}</p> : null}
    </div>
  );
}

export function Section({ title, children, className }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn("mb-6", className)}>
      {title ? <h2 className="mb-2 text-base font-semibold text-ink">{title}</h2> : null}
      {children}
    </section>
  );
}

export function SampleTag() {
  return (
    <span className="ml-2 rounded bg-warning-bg px-1.5 py-0.5 text-[11px] font-medium text-warning">Sample</span>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warning" | "critical"; children: ReactNode }) {
  const tones = {
    info: "bg-tint text-ink",
    warning: "bg-warning-bg text-warning",
    critical: "bg-critical-bg text-critical",
  } as const;
  return (
    <div role={tone === "critical" ? "alert" : "status"} className={cn("rounded-lg px-3 py-2 text-sm", tones[tone])}>
      {children}
    </div>
  );
}

/** The bar fixed at the bottom of each step: the running total and the next action. */
export function StickyFooter({ amount, caption, children }: { amount?: number | null; caption?: string; children: ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-card">
      <div className="mx-auto flex w-full max-w-md items-center justify-between gap-3 px-5 py-3">
        <div aria-live="polite" className="min-w-0">
          {amount !== undefined && amount !== null ? (
            <p className="text-lg font-semibold text-ink tabular-nums">{formatNaira(amount)}</p>
          ) : null}
          {caption ? <p className="truncate text-xs text-muted">{caption}</p> : null}
        </div>
        <div className="shrink-0">{children}</div>
      </div>
    </div>
  );
}

const VEHICLE_HELP: Record<string, string> = {
  bicycle: "One agent shops and rides it to you",
  walker: "Agent shops on foot, then brings it by rider, keke or taxi",
  motorbike: "For heavy lists or long distances",
};

export function OptionCard({
  option,
  selected,
  onSelect,
  name = "vehicle",
}: {
  option: QuoteOption;
  selected: boolean;
  onSelect: () => void;
  name?: string;
}) {
  return (
    <label
      className={cn(
        "flex min-h-11 cursor-pointer items-start gap-3 rounded-card border bg-card p-4",
        selected ? "border-primary ring-2 ring-primary" : "border-line",
      )}
    >
      <input type="radio" name={name} checked={selected} onChange={onSelect} className="mt-1 size-4 accent-[#075e54]" />
      <span className="flex-1">
        <span className="flex items-center gap-2 font-medium text-ink">
          {option.label}
          {option.best ? (
            <span className="rounded bg-tint px-1.5 py-0.5 text-[11px] font-medium text-primary">Best for this list</span>
          ) : null}
        </span>
        <span className="block text-sm text-muted">{VEHICLE_HELP[option.vehicle] ?? ""}</span>
      </span>
      <span className="font-semibold text-ink tabular-nums">{formatNaira(option.fees_kobo)}</span>
    </label>
  );
}

/** Food budget, each fee and the total for the chosen option. */
export function CostCard({ order, option }: { order: Order; option: QuoteOption | null | undefined }) {
  const items = order.items.length;
  return (
    <dl className="space-y-1.5 rounded-card border border-line bg-card p-4 text-sm">
      <Row label="Shopping budget" value={order.basket_kobo} />
      {option ? (
        <>
          <Row label={`Shopping (${items} item${items === 1 ? "" : "s"})`} value={option.shopping_fee_kobo} />
          <Row
            label={`Delivery (${option.label.toLowerCase()}, ${formatKm(order.quote?.distance_m)})`}
            value={option.delivery_fee_kobo}
          />
          <Row label="Service fee" value={option.service_fee_kobo} />
          <div className="mt-2 flex justify-between border-t border-line pt-2 text-base font-semibold text-ink">
            <dt>Total</dt>
            <dd className="tabular-nums">{formatNaira(option.total_kobo)}</dd>
          </div>
        </>
      ) : null}
    </dl>
  );
}

function Row({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex justify-between text-ink">
      <dt className="text-muted">{label}</dt>
      <dd className="tabular-nums">{formatNaira(value)}</dd>
    </div>
  );
}

export function selectedOption(order: Order): QuoteOption | undefined {
  return order.quote?.options.find((o) => o.vehicle === order.vehicle);
}
