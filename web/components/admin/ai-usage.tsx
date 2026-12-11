"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Card } from "@/components/ui/card";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatNaira } from "@/lib/money";
import { cn } from "@/lib/utils";

// Board: docs/wireframes/png/admin-ai-usage.png. Photo checks and rule questions arrive with
// Intelligence stage 1; their rows aren't shown until then.

type Range = "today" | "7d" | "30d";
type Usage = components["schemas"]["AiUsageOut"];
type ProviderRow = components["schemas"]["ProviderRow"];

const RANGES: { key: Range; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "7d", label: "7 days" },
  { key: "30d", label: "30 days" },
];

const count = (n: number) => n.toLocaleString("en-NG");
const dash = (n: number | null | undefined, show: (v: number) => string = count) =>
  n === null || n === undefined ? "–" : show(n);
const percent = (bp: number) => `${(bp / 100).toLocaleString("en-NG", { maximumFractionDigits: 1 })}%`;

function subtitle(range: Range, since: string): string {
  const day = new Date(since).toLocaleDateString("en-GB", { timeZone: "Africa/Lagos", day: "numeric", month: "short" });
  const span = range === "today" ? `today, ${day}` : `since ${day}`;
  return `Finance · ${span} · free tiers only (no card)`;
}

function Tile({ label, value, note, tone }: { label: string; value: string; note: string; tone?: "warning" | "critical" }) {
  return (
    <Card className="p-5">
      <p className="text-sm text-muted">{label}</p>
      <p
        className={cn(
          "font-heading text-[28px] font-semibold tabular-nums text-ink",
          tone === "warning" && "text-warning",
          tone === "critical" && "text-critical",
        )}
      >
        {value}
      </p>
      <p className="text-sm text-muted">{note}</p>
    </Card>
  );
}

function Status({ row }: { row: ProviderRow }) {
  if (row.status === "not_set_up") {
    return (
      <span className="inline-flex items-center gap-2 text-muted">
        <span aria-hidden className="size-2 rounded-full bg-muted" />
        Not set up
      </span>
    );
  }
  const text =
    row.status === "neurons" && row.neurons_used !== null && row.neurons_used !== undefined
      ? `≈${count(row.neurons_used)} of ${count(row.neurons_daily ?? 10_000)} neurons`
      : "Free tier";
  const over = row.status === "neurons" && (row.neurons_used ?? 0) >= (row.neurons_daily ?? 10_000);
  return (
    <span className={cn("inline-flex items-center gap-2", over ? "text-warning" : "text-primary")}>
      <span aria-hidden className={cn("size-2 rounded-full", over ? "bg-warning" : "bg-primary")} />
      {text}
    </span>
  );
}

function Tiles({ usage }: { usage: Usage }) {
  const cost = usage.cost_per_order_kobo;
  const costTone = cost > usage.budget_kobo ? "critical" : cost > usage.target_kobo ? "warning" : undefined;
  const rules =
    usage.rules_share_bp === null || usage.rules_share_bp === undefined
      ? "no lists yet"
      : `after rules handled ${percent(usage.rules_share_bp)} of lines`;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Tile
        label="AI cost per order"
        value={formatNaira(cost)}
        note={`Target ≤ ${formatNaira(usage.target_kobo)} · cap ${formatNaira(usage.budget_kobo)}`}
        tone={costTone}
      />
      <Tile label="Model calls" value={count(usage.calls)} note={rules} />
      <Tile label="Fallbacks" value={count(usage.fallbacks)} note="to the next provider" />
      <Tile
        label="Rate-limited"
        value={count(usage.rate_limited)}
        note={`${percent(usage.rate_limited_bp)} of calls`}
        tone={usage.rate_limited > 0 ? "warning" : undefined}
      />
    </div>
  );
}

function Providers({ rows }: { rows: ProviderRow[] }) {
  return (
    <Card className="overflow-x-auto p-0">
      <h2 className="px-5 pt-5 pb-3 font-heading text-base font-semibold text-ink">By provider</h2>
      <table className="w-full text-left text-sm">
        <thead className="bg-ground text-muted">
          <tr>
            <th className="px-5 py-2 font-medium">Provider</th>
            <th className="py-2 font-medium">Used for</th>
            <th className="py-2 font-medium">Calls</th>
            <th className="py-2 font-medium">Rate-limited</th>
            <th className="py-2 font-medium">Errors</th>
            <th className="py-2 font-medium">Cost</th>
            <th className="py-2 pr-5 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.provider}-${r.label}-${r.used_for}`} className="border-t border-line">
              <td className="px-5 py-3 font-semibold text-ink">{r.label}</td>
              <td className="py-3">{r.used_for}</td>
              <td className="py-3 tabular-nums">{dash(r.calls)}</td>
              <td className="py-3 tabular-nums">{dash(r.rate_limited)}</td>
              <td className="py-3 tabular-nums">{dash(r.errors)}</td>
              <td className="py-3 tabular-nums">{dash(r.cost_kobo, formatNaira)}</td>
              <td className="py-3 pr-5">
                <Status row={r} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Purposes({ rows }: { rows: Usage["purposes"] }) {
  return (
    <Card className="overflow-x-auto p-0">
      <h2 className="px-5 pt-5 pb-3 font-heading text-base font-semibold text-ink">By purpose</h2>
      <table className="w-full text-left text-sm">
        <thead className="bg-ground text-muted">
          <tr>
            <th className="px-5 py-2 font-medium">Purpose</th>
            <th className="py-2 font-medium">Orders</th>
            <th className="py-2 font-medium">Calls</th>
            <th className="py-2 font-medium">Per order</th>
            <th className="py-2 pr-5 font-medium">Done without AI</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.task} className="border-t border-line">
              <td className="px-5 py-3 text-ink">{r.label}</td>
              <td className="py-3 tabular-nums">{count(r.orders)}</td>
              <td className="py-3 tabular-nums">{count(r.calls)}</td>
              <td className="py-3 tabular-nums">{r.per_order === null || r.per_order === undefined ? "–" : r.per_order.toFixed(1)}</td>
              <td className="py-3 pr-5">{r.without_ai ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

export function AiUsagePanel() {
  const [range, setRange] = useState<Range>("today");
  const usage = useQuery({
    queryKey: ["admin", "ai-usage", range],
    queryFn: async () => {
      const { data, error } = await api.GET("/v1/admin/ai-usage", { params: { query: { range } } });
      if (error !== undefined || data === undefined) throw new Error(problemMessage(error));
      return data;
    },
    refetchInterval: 60_000,
  });
  return (
    <div className="flex max-w-6xl flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold text-ink">AI usage</h1>
          <p className="text-sm text-muted">{usage.data ? subtitle(range, usage.data.since) : "Free tiers only (no card)"}</p>
        </div>
        <div role="group" aria-label="Period" className="inline-flex gap-0.5 rounded-full bg-ground p-1">
          {RANGES.map((r) => (
            <button
              key={r.key}
              type="button"
              aria-pressed={range === r.key}
              onClick={() => setRange(r.key)}
              className="min-h-8 rounded-full px-3 text-sm font-medium text-muted aria-pressed:bg-primary aria-pressed:text-white"
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>
      {usage.error ? (
        <p role="alert" className="text-sm text-critical">
          {usage.error.message}
        </p>
      ) : null}
      {usage.data ? (
        <>
          {usage.data.alerts.map((text) => {
            const [first, ...rest] = text.split(/(?<=\.) /);
            return (
              <p key={text} role="status" className="rounded-xl border border-amber bg-warning-bg px-4 py-3 text-sm text-warning">
                <strong>{first}</strong> {rest.join(" ")}
              </p>
            );
          })}
          <Tiles usage={usage.data} />
          <Providers rows={usage.data.providers} />
          <Purposes rows={usage.data.purposes} />
        </>
      ) : usage.isLoading ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : null}
    </div>
  );
}
