"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { HELD_SAFE, Section } from "@/components/order/parts";
import { formatKm, formatNaira, formatQuantity } from "@/lib/money";
import { ApiError, getQuote } from "@/lib/order/api";

/** A read-only quote, linked from WhatsApp quotes too long for one message. */
export function QuoteScreen() {
  const { token } = useParams<{ token: string }>();
  const quote = useQuery({ queryKey: ["quote", token], queryFn: () => getQuote(token), retry: false });
  if (quote.error instanceof ApiError) {
    return (
      <>
        <h1 className="mb-2 text-2xl font-semibold text-ink">Quote not available</h1>
        <p className="text-sm text-muted">{quote.error.message} Send your list again on WhatsApp for fresh prices.</p>
      </>
    );
  }
  const data = quote.data;
  if (!data) return <RunnsLoader size={28} />;
  return (
    <>
      <p className="text-sm text-muted">Quote for order {data.code}</p>
      <h1 className="mb-5 text-2xl font-semibold text-ink">
        Your list at {data.market ?? "the market"} ({formatKm(data.quote.distance_m)})
      </h1>
      <Section title="Items">
        <ul className="divide-y divide-line rounded-card border border-line bg-card text-sm">
          {data.items.map((item, i) => (
            <li key={`${item.name}-${i}`} className="flex justify-between gap-3 px-4 py-3">
              <span className="text-ink">
                {item.name}
                {item.kind === "B" ? <span className="text-muted"> · {formatQuantity(item.quantity_milli)} {item.unit}</span> : null}
              </span>
              <span className="text-ink tabular-nums">
                {item.kind === "A" ? `up to ${formatNaira(item.cap_kobo)}` : item.kind === "B" ? `about ${formatNaira(item.est_kobo)}` : "not priced"}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-sm text-ink">Food budget: {formatNaira(data.basket_kobo)}</p>
      </Section>
      <Section title="Fees by how it gets to you">
        <ul className="space-y-2 text-sm">
          {data.quote.options.map((o) => (
            <li key={o.vehicle} className="flex justify-between rounded-card border border-line bg-card px-4 py-3">
              <span className="text-ink">
                {o.label}
                {o.best ? <span className="ml-2 rounded bg-tint px-1.5 py-0.5 text-[11px] text-primary">Best for this list</span> : null}
              </span>
              <span className="text-ink tabular-nums">
                {formatNaira(o.fees_kobo)} · total {formatNaira(o.total_kobo)}
              </span>
            </li>
          ))}
        </ul>
        {data.quote.notes.map((n) => (
          <p key={n} className="mt-2 text-xs text-muted">
            {n}
          </p>
        ))}
      </Section>
      <p className="text-sm text-ink">{HELD_SAFE}</p>
      <p className="mt-4 text-sm text-muted">
        Go back to WhatsApp and tap an option to order. Prefer the website? <Link href="/order" className="underline">Start here</Link>.
      </p>
    </>
  );
}
